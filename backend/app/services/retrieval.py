"""在线检索：稠密向量 + BM25 双路召回 → RRF 融合 → CrossEncoder 精排。"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

from app.core import observability as obs
from app.core.logging import get_logger
from app.domain.entities import Chunk, Element, ElementType, Hit
from app.pipelines.feedback_signals import collect_feedback_terms
from app.pipelines.hyde import HYDE_PROMPT_VERSION, build_hyde_messages, parse_hyde
from app.pipelines.l0_routing import PaperL0, route_papers
from app.pipelines.query_plan import INTENT_SIMPLE, classify_intent
from app.pipelines.lexicon import expand_query
from app.pipelines.maxsim import MAXSIM_VERSION, blend_scores, maxsim_score
from app.pipelines.query_plan import classify_intent, multi_query_views
from app.repositories.bm25_repo import tokenize
from app.services.container import Container
from app.schemas.chat import Evidence, StageInfo

logger = get_logger(__name__)

RERANK_CANDIDATES = 40
# Dartboard Retrieval 思路的轻量版：相关性权重 0.72，冗余惩罚 0.28。
# 不用 LLM/向量相似度外挂，复用 BM25 分词做词面 Jaccard，降级模式也可用。
MMR_LAMBDA = 0.72
MMR_TEXT_CHARS = 600

# 查询里出现的图/表/公式引用：用来触发"正文分析句 + 原图 + caption"三件套联动召回
_ANCHOR_Q_RE = re.compile(
    r"(?:figure|fig\.?|图)\s*(?P<fig_no>\d+[a-zA-Z]?)|"
    r"(?:table|tab\.?|表)\s*(?P<table_no>\d+[a-zA-Z]?)|"
    r"(?:eq(?:uation)?|公式)\s*(?P<eq_no>\d+[a-zA-Z]?)|"
    r"(?:section|sec\.?|§)\s*(?P<sec_en>\d+(?:\.\d+)*)|"
    r"第\s*(?P<sec_cn>\d+(?:\.\d+)*)\s*(?:节|章)|"
    r"(?:appendix|app\.?|附录)\s*(?P<app_no>[A-Za-z]\b|\d+(?:\.\d+)*)",
    re.I,
)


def _detect_anchor(query: str):
    """从问题中识别图/表/公式/章节/附录引用，如 'Figure 3' / 'Sec.4.2' / '附录 A'。"""
    m = _ANCHOR_Q_RE.search(query or "")
    if not m:
        return None
    if m.group("fig_no"):
        return ("fig", m.group("fig_no"))
    if m.group("table_no"):
        return ("table", m.group("table_no"))
    if m.group("eq_no"):
        return ("eq", m.group("eq_no"))
    if m.group("sec_en") or m.group("sec_cn"):
        return ("sec", m.group("sec_en") or m.group("sec_cn"))
    if m.group("app_no"):
        return ("app", m.group("app_no").lower())
    return None


def _anchor_surface(kind: str, number: str) -> str:
    if kind == "fig":
        return f"figure {number} fig {number}"
    if kind == "table":
        return f"table {number}"
    if kind == "eq":
        return f"equation {number} formula {number}"
    if kind == "sec":
        return f"section {number} sec {number} 第{number}节 章节{number}"
    return f"appendix {number} app {number} 附录{number}"


def _boost_anchor(
    fused: list[tuple[str, float]],
    chunk_map: dict[str, Chunk],
    anchor: tuple[str, str] | None,
) -> list[tuple[str, float]]:
    """把引用了同一图/表/公式的正文块与图表块一起抬升（可复用于补召回轮）。"""
    if not anchor:
        return fused
    kind, number = anchor
    ak = f"{kind}{number}"
    boosted: list[tuple[str, float]] = []
    for cid, score in fused:
        chunk = chunk_map.get(cid)
        hit = False
        if chunk is not None:
            if ak in (chunk.ref_anchors or []):
                hit = True
            if kind == "fig" and chunk.figure_no == number:
                hit = True
            if kind == "table" and chunk.table_no == number:
                hit = True
            # 章节/附录没有独立的编号字段：用 ref_anchors 或 section_path 中的编号匹配
            if kind == "sec" and chunk.section_path:
                if re.search(rf"(?<!\d){re.escape(number)}(?!\d)", chunk.section_path):
                    hit = True
            if kind == "app" and chunk.section_path:
                if re.search(rf"(?<![A-Za-z]){re.escape(number)}(?![A-Za-z])", chunk.section_path, re.I):
                    hit = True
        boosted.append((cid, score + (0.25 if hit else 0.0)))
    return sorted(boosted, key=lambda x: x[1], reverse=True)


@dataclass
class RetrievalOutcome:
    hits: list[Hit]
    stages: list[StageInfo]
    query_used: str
    expand_terms: list[str] = field(default_factory=list)
    expanded_query: str = ""
    # 精排后的完整候选阶梯（含未入选的尾部），供检索轨迹面板展示"为什么是这几条"
    candidates: list[Hit] = field(default_factory=list)
    # 置信门控：精排分低于「最高分 × 门控比」的噪声候选被丢弃的数量
    noise_filtered: int = 0
    gate_threshold: float = 0.0
    # HyDE：假设文档是否启用、模型生成的假设片段（写进轨迹可解释）
    hyde_enabled: bool = False
    hyde_document: str = ""
    # QUICK / THINKING 检索档位（OpenViking 思路）
    retrieval_mode: str = "thinking"
    # L0 摘要前置路由报告
    l0_route: dict = field(default_factory=dict)
    # 低置信自适应补召回：是否触发、触发原因、有效证据净增
    adaptive_recall: bool = False
    adaptive_reason: str = ""
    adaptive_gain: int = 0
    # 反馈闭环：本次从近期差评复用、且只追加到 BM25 的检索词
    feedback_terms: list[str] = field(default_factory=list)


class RetrievalService:
    def __init__(self, container: Container) -> None:
        self.c = container

    def _build_candidates(
        self,
        fused: list[tuple[str, float]],
        chunk_map: dict[str, Chunk],
        dense: list[tuple[str, float]],
        sparse: list[tuple[str, float]],
        *,
        max_items: int = RERANK_CANDIDATES,
    ) -> list[Hit]:
        candidates: list[Hit] = []
        for rank, (cid, score) in enumerate(fused[:max_items], start=1):
            chunk = chunk_map.get(cid)
            if chunk is None:
                continue
            candidates.append(
                Hit(
                    chunk=chunk,
                    fused_score=score,
                    dense_rank=_rank_of(dense, cid),
                    sparse_rank=_rank_of(sparse, cid),
                )
            )
        return candidates

    async def _rerank_candidates(self, candidates: list[Hit], query: str) -> list[Hit]:
        """精排候选阶梯；父块上下文只取一次，供上下文增强精排复用。"""
        if not candidates:
            return []
        parent_ids = [h.chunk.parent_chunk_id for h in candidates if h.chunk.parent_chunk_id]
        parent_map = self.c.papers.get_chunks(parent_ids) if parent_ids else {}
        docs = [self._doc_of(h, parent_map=parent_map) for h in candidates]
        ranked = await self.c.reranker.rerank(query, docs, len(candidates))
        ladder = [candidates[i] for i, _ in ranked]
        for score, hit in zip([s for _, s in ranked], ladder):
            hit.rerank_score = score
        return ladder

    def _apply_maxsim(
        self, ladder: list[Hit], query: str, stages: list[StageInfo]
    ) -> list[Hit]:
        """精排后融合轻量 MaxSim 近似分；不改 rerank_score，门控口径保持不变。"""
        settings = self.c.settings
        enabled = getattr(settings, "MAXSIM_RERANK_ENABLED", True)
        weight = float(getattr(settings, "MAXSIM_BLEND_WEIGHT", 0.15))
        if not enabled or weight <= 0 or not ladder:
            return ladder

        parent_ids = [h.chunk.parent_chunk_id for h in ladder if h.chunk.parent_chunk_id]
        parent_map = self.c.papers.get_chunks(parent_ids) if parent_ids else {}
        docs = [self._doc_of(h, parent_map=parent_map)[:4000] for h in ladder]
        sims = [maxsim_score(query, doc) for doc in docs]
        finals = blend_scores([h.rerank_score for h in ladder], sims, weight)
        for hit, sim, final in zip(ladder, sims, finals):
            hit.maxsim_score = round(sim, 6)
            hit.final_score = round(final, 6)
        ladder = sorted(ladder, key=lambda h: h.final_score, reverse=True)
        stages.append(StageInfo(
            name="maxsim_rank",
            elapsed_ms=0,
            detail=(
                f"{MAXSIM_VERSION}: 逐词 MaxSim 近似融合 w={weight:.2f}，"
                f"最高近似分 {max(sims):.3f}；非 ColBERT，无模型推理"
            ),
        ))
        return ladder

    async def _adaptive_recall_round(
        self,
        *,
        expanded: str,
        sparse_query: str,
        paper_ids: list[str] | None,
        settings,
        anchor: tuple[str, str] | None,
        vec: list[float],
        reason: str,
        stages: list[StageInfo],
    ) -> tuple[list[Hit], float, int, StageInfo]:
        """低置信时按更大深度重召回一轮，并复用同一套融合/去冗余/精排逻辑。"""
        depth = max(2, getattr(settings, "ADAPTIVE_RECALL_DEPTH_FACTOR", 2))
        dense_depth = settings.TOP_K_DENSE * depth
        sparse_depth = settings.TOP_K_SPARSE * depth
        t = time.perf_counter()

        dense2 = await asyncio.to_thread(
            self.c.vector.search, vec, dense_depth, paper_ids
        )
        sparse2 = await asyncio.to_thread(
            self.c.bm25.search, sparse_query, sparse_depth, paper_ids
        )
        fused2 = _rrf(dense2, sparse2, k=settings.RRF_K)
        chunk_map2: dict[str, Chunk] = self.c.papers.get_chunks([cid for cid, _ in fused2])
        fused2 = _diversify_by_paper(fused2, chunk_map2)
        fused2 = _boost_anchor(fused2, chunk_map2, anchor)
        fused2 = _mmr_rerank(fused2, chunk_map2, max_items=RERANK_CANDIDATES)

        candidates2 = self._build_candidates(fused2, chunk_map2, dense2, sparse2)
        ladder2 = await self._rerank_candidates(candidates2, expanded)
        ladder2 = self._apply_maxsim(ladder2, expanded, stages)
        gate = settings.EVIDENCE_CONFIDENCE_GATE
        gate_threshold2 = (
            max((h.rerank_score for h in ladder2), default=0.0) * gate if gate > 0 else 0.0
        )
        gated2, noise2 = _apply_confidence_gate(ladder2, gate_threshold2)
        stage = StageInfo(
            name="adaptive_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=(
                f"触发原因：{reason}；召回深度 ×{depth} "
                f"({settings.TOP_K_DENSE}/{settings.TOP_K_SPARSE} → {dense_depth}/{sparse_depth})；"
                f"重筛后 {len(gated2)} 条有效证据"
            ),
        )
        return gated2, gate_threshold2, noise2, stage

    async def _hyde_dense_recall(
        self, question: str, paper_ids: list[str] | None, stages: list[StageInfo]
    ) -> tuple[list[tuple[str, float]], str]:
        """HyDE：让 LLM 写一段假设的英文论文片段，用它而非原问题做向量召回。

        中文提问与英文论文库存在语义错位；假设片段在术语/措辞上更贴近论文正文，
        能补一路「问题词面之外」的稠密召回。作为额外一路并入 dense（RRF 按名次融合）。

        保守原则：stub/关闭/生成失败/空输出一律跳过，返回空列表，绝不影响原有召回。
        """
        settings = self.c.settings
        if not getattr(settings, "HYDE_ENABLED", True) or self.c.llm.is_stub:
            stages.append(StageInfo(
                name="hyde_recall", elapsed_ms=0,
                detail="stub/已关闭 → 跳过假设文档召回",
            ))
            return [], ""

        t = time.perf_counter()
        try:
            msgs = build_hyde_messages(question)
            result = await self.c.llm.chat(msgs, temperature=0.2, max_tokens=200)
            obs.add_tokens(result.usage)
            hypo = parse_hyde(result.text)
            self.c.devlog.record(
                "hyde",
                provider=result.provider,
                model=result.model,
                messages=[m.to_log() for m in msgs],
                output=hypo,
                elapsed_ms=result.elapsed_ms,
                tags=["online", "hyde", HYDE_PROMPT_VERSION],
            )
        except Exception as exc:  # noqa: BLE001 - 增强信号不能打断检索
            logger.warning("hyde_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("hyde_generation_failed", fallback="original_query_recall",
                        error=type(exc).__name__)
            stages.append(StageInfo(
                name="hyde_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=f"假设文档生成失败，回退原检索：{type(exc).__name__}",
            ))
            return [], ""

        if not hypo:
            stages.append(StageInfo(
                name="hyde_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail="假设文档为空，跳过",
            ))
            return [], ""

        try:
            vec = await self.c.embedder.embed_one(hypo)
            hits = await asyncio.to_thread(
                self.c.vector.search, vec, settings.TOP_K_DENSE,
                list(paper_ids) if paper_ids else None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("hyde_embed_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("hyde_embed_failed", fallback="original_query_recall",
                        error=type(exc).__name__)
            stages.append(StageInfo(
                name="hyde_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=f"假设文档嵌入失败，回退原检索：{type(exc).__name__}",
            ))
            return [], ""

        stages.append(StageInfo(
            name="hyde_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=(
                f"{HYDE_PROMPT_VERSION}: 假设片段 {len(hypo)} 字"
                f"（{hypo[:60]}…）→ {len(hits)} hits"
            ),
        ))
        return hits, hypo

    async def retrieve(
        self, query: str, paper_ids: list[str] | None = None, top_k: int | None = None,
        mode: str | None = None,
    ) -> RetrievalOutcome:
        started = time.perf_counter()
        settings = self.c.settings
        k = top_k or settings.RERANK_TOP_K
        stages: list[StageInfo] = []

        # QUICK / THINKING 分级（借鉴 OpenViking）：
        # QUICK（simple）直接按融合序出候选，不跑 CrossEncoder；
        # THINKING（complex/cross_paper）按 QUICK_DEPTH_FACTOR 加深召回再精排。
        mode_enabled = getattr(settings, "RETRIEVAL_MODE_ENABLED", True)
        if mode is None:
            intent = classify_intent(query)
            mode = "quick" if (mode_enabled and intent == INTENT_SIMPLE) else "thinking"
        depth = (
            max(2, getattr(settings, "RETRIEVAL_QUICK_DEPTH_FACTOR", 2))
            if mode == "thinking" and mode_enabled else 1
        )
        dense_k = settings.TOP_K_DENSE * depth
        sparse_k = settings.TOP_K_SPARSE * depth
        stages.append(StageInfo(
            name="retrieval_mode", elapsed_ms=0,
            detail=(
                f"{mode.upper()}：召回深度 dense={dense_k}/sparse={sparse_k}"
                + ("；跳过 CrossEncoder 精排" if mode == "quick" else "；加深召回后精排")
                if mode_enabled else "已关闭 → 固定 THINKING 深度"
            ),
        ))

        # 0) 中英双语查询扩展（中文用户 × 英文论文库的跨语言桥接）
        # 提前到 L0 路由之前：路由打分也用扩展后的英文术语，避免中文问句对英文摘要全 0 分。
        expanded, lex_hits = expand_query(query)

        # 0-) L0 摘要前置路由（OpenViking 先读摘要再读正文）：跨论文且候选较多时，
        # 先用论文 abstract 筛出该深挖的几篇，缩小后续所有召回的 paper_ids 范围。
        l0_report = {}
        if getattr(settings, "L0_ROUTING_ENABLED", True):
            try:
                intent_now = classify_intent(query)
                all_papers = self.c.papers.list_all()
                l0_input = [
                    PaperL0(paper_id=p.paper_id, title=p.title, abstract=p.abstract)
                    for p in all_papers
                ]
                routed_ids, route = route_papers(
                    expanded, l0_input,
                    enabled=True,
                    intent=intent_now,
                    explicit_ids=list(paper_ids) if paper_ids else None,
                    max_keep=getattr(settings, "L0_ROUTING_MAX_KEEP", 4),
                )
                l0_report = {
                    "version": route.version,
                    "candidate_papers": route.candidate_papers,
                    "kept_papers": route.kept_papers,
                    "kept_ids": route.kept_ids,
                    "reason": route.reason,
                }
                if routed_ids:
                    paper_ids = routed_ids
                stages.append(StageInfo(
                    name="l0_routing", elapsed_ms=0,
                    detail=route.reason or f"L0 不筛选（{route.candidate_papers} 篇全检）",
                ))
            except Exception as exc:  # noqa: BLE001 - 路由失败回退全量检索
                logger.warning("l0_routing_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                obs.degrade("l0_routing_failed", fallback="full_corpus_recall",
                            error=type(exc).__name__)
                l0_report = {"error": type(exc).__name__}
                stages.append(StageInfo(
                    name="l0_routing", elapsed_ms=0,
                    detail=f"L0 路由失败，回退全量检索：{type(exc).__name__}",
                ))

        # 0.5) 交叉引用锚点：问题提到某张图/表/公式时，注入锚点同义词，
        # 让"正文分析句 + 原图 + caption"三件套都能被召回（普通 RAG 常只召回 caption）
        anchor = _detect_anchor(query)
        if anchor:
            kind, number = anchor
            expanded = f"{expanded} {_anchor_surface(kind, number)}"
            stages.append(
                StageInfo(name="anchor_link", elapsed_ms=0,
                          detail=f"检测到引用锚点 {kind} {number}，联动正文分析句+原图+caption")
            )

        if lex_hits:
            stages.append(
                StageInfo(name="query_expand", elapsed_ms=0,
                          detail=f"双语扩展：{'、'.join(lex_hits[:6])}")
            )

        # 0.7) 反馈闭环：近期相似差评共同认可的检索词只追加到 BM25，
        # 不改 dense query，避免单条反馈改变用户问题的语义向量。
        feedback_terms, feedback_meta = collect_feedback_terms(
            getattr(self.c, "feedback", None), query,
            window_days=getattr(settings, "FEEDBACK_SIGNAL_WINDOW_DAYS", 30),
            min_support=getattr(settings, "FEEDBACK_SIGNAL_MIN_SUPPORT", 2),
            max_terms=getattr(settings, "FEEDBACK_SIGNAL_MAX_TERMS", 3)
            if getattr(settings, "FEEDBACK_SIGNAL_ENABLED", True) else 0,
        )
        sparse_query = f"{expanded} {' '.join(feedback_terms)}".strip() if feedback_terms else expanded
        if feedback_terms:
            stages.append(StageInfo(
                name="feedback_loop", elapsed_ms=0,
                detail=(
                    f"复用 {feedback_meta.get('similar', 0)} 条相似差评的词："
                    f"{'、'.join(feedback_terms)}（仅进 BM25，≥2 条支持才启用）"
                ),
            ))

        # 1) 稠密向量召回。向量库/嵌入不可用时降级成纯 BM25，而不是让整条问答返回 500。
        t = time.perf_counter()
        vector_ok = True
        vec: list[float] = []
        dense: list[tuple[str, float]] = []
        try:
            vec = await self.c.embedder.embed_one(expanded)
            dense = await asyncio.to_thread(
                self.c.vector.search, vec, dense_k, list(paper_ids) if paper_ids else None
            )
        except Exception as exc:  # noqa: BLE001 - 召回降级，稀疏路仍可用
            vector_ok = False
            error_name = type(exc).__name__
            logger.warning("dense_recall_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("vector_recall_failed", fallback="bm25_only", error=error_name)
        stages.append(StageInfo(
            name="dense_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=(
                f"{len(dense)} hits"
                if vector_ok else f"降级为纯 BM25：稠密路不可用"
            ),
        ))

        # 1.5) 多查询扩展（Multi-Query Retrieval，借鉴 CORTEX/LightRAG）：
        # 复杂/跨论文问题按概念维度生成互补视角，各自独立召回后按 RRF 并入 dense。
        # 简单问题不触发（multi_query_views 返回空），降级模式因是纯词典规则同样可用。
        views = multi_query_views(query, classify_intent(query))
        if views and vector_ok:
            try:
                view_vecs = await self.c.embedder.embed(views)
                view_results = await asyncio.gather(*[
                    asyncio.to_thread(
                        self.c.vector.search, v, dense_k,
                        list(paper_ids) if paper_ids else None,
                    )
                    for v in view_vecs
                ])
                # 把每个视角当作一条独立召回路，RRF 融合进 dense（去重后仍按相关性排序）。
                # 截断回 TOP_K_DENSE：保持稠密路召回深度语义一致，避免多视角把候选池放大数倍，
                # 也让下游 _rank_of 给出的 dense_rank 落在稳定区间。
                merged = _rrf_multi([dense] + list(view_results), k=settings.RRF_K)
                dense = merged[:dense_k]
                stages.append(StageInfo(
                    name="multi_query", elapsed_ms=0,
                    detail=f"{len(views)} 视角扩展并入 dense：{'、'.join(views)}",
                ))
            except Exception as exc:  # noqa: BLE001 - 增强路失败保留原 dense
                logger.warning("multi_query_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                obs.degrade("multi_query_failed", fallback="original_dense",
                            error=type(exc).__name__)
                stages.append(StageInfo(
                    name="multi_query", elapsed_ms=0,
                    detail=f"多视角召回失败，沿用原 dense：{type(exc).__name__}",
                ))

        # 1.6) HyDE 假设文档召回（独立可关）：作为额外一路并入 dense。
        # 与多查询扩展互补——后者靠词面概念词，HyDE 靠模型生成的"像论文"的片段。
        hyde_hits, hyde_document = [], ""
        if vector_ok:
            hyde_hits, hyde_document = await self._hyde_dense_recall(
                query, list(paper_ids) if paper_ids else None, stages
            )
        if hyde_hits:
            dense = _rrf_multi([dense, hyde_hits], k=settings.RRF_K)[:dense_k]

        # 2) BM25 稀疏召回；向量路已经挂了时，这一路是唯一证据来源，失败必须可见
        t = time.perf_counter()
        try:
            sparse = await asyncio.to_thread(
                self.c.bm25.search, sparse_query, sparse_k, list(paper_ids) if paper_ids else None
            )
            sparse_detail = f"{len(sparse)} hits"
        except Exception as exc:  # noqa: BLE001
            sparse = []
            sparse_detail = f"稀疏路不可用：{type(exc).__name__}"
            logger.warning("bm25_recall_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("bm25_recall_failed", fallback="no_sparse_evidence",
                        error=type(exc).__name__)
        stages.append(StageInfo(name="bm25_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
                                detail=sparse_detail))

        # 3) RRF 融合
        t = time.perf_counter()
        fused = _rrf(dense, sparse, k=settings.RRF_K)
        stages.append(StageInfo(name="rrf_fusion", elapsed_ms=int((time.perf_counter() - t) * 1000),
                                detail=f"{len(fused)} merged"))

        # 4) 取回分块实体（多篇库场景先按论文轮询交织，防止单篇霸榜）
        chunk_map: dict[str, Chunk] = self.c.papers.get_chunks([cid for cid, _ in fused])
        fused = _diversify_by_paper(fused, chunk_map)

        # 4.5) 锚点联动：把"正文里引用了该图/表/公式的句子"与对应图/表块一起抬升，
        # 确保当用户问"Figure 3"时，正文分析句 + 原图 + caption 三件套同时进入候选
        fused = _boost_anchor(fused, chunk_map, anchor)

        # 4.7) 相关性 + 多样性联合排序：抑制近似重复块霸榜（Dartboard 轻量版）。
        # 放在论文轮询交织与锚点抬升之后，避免把"锚点三件套"误判为冗余。
        before_mmr = len(fused)
        fused = _mmr_rerank(fused, chunk_map, max_items=RERANK_CANDIDATES)
        stages.append(StageInfo(
            name="diversity_rank", elapsed_ms=0,
            detail=f"MMR λ={MMR_LAMBDA}：{before_mmr} → {len(fused)} 候选，抑制重复块",
        ))

        # 5) 精排：THINKING 用 CrossEncoder；QUICK 跳过（简单问题省一次模型推理），
        # 直接用 RRF 融合序，并把 fused_score 写进 rerank_score，保持下游门控/轨迹口径一致。
        t = time.perf_counter()
        candidates = self._build_candidates(fused, chunk_map, dense, sparse)
        if mode == "quick" and mode_enabled:
            for hit in candidates:
                hit.rerank_score = hit.fused_score
            ladder = candidates
            stages.append(StageInfo(
                name="quick_rank", elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=f"QUICK：跳过 CrossEncoder，沿用 RRF 融合序（{len(ladder)} 条）",
            ))
        else:
            ladder = await self._rerank_candidates(candidates, expanded)

        # 5.4) 轻量 MaxSim 近似重排：补一路逐词精确术语信号。
        # 融合只改最终顺序，rerank_score 原值保留给置信门控，避免改变既有门控口径。
        ladder = self._apply_maxsim(ladder, expanded, stages)

        # 5.5) 置信门控：精排分低于「最高分 × 门控比」的噪声候选直接丢弃（不送 VLM/生成），
        # 降低普通 RAG 因无门控而把无关段落强行拼进答案的风险
        gate = settings.EVIDENCE_CONFIDENCE_GATE
        max_score = max((h.rerank_score for h in ladder), default=0.0)
        gate_threshold = max_score * gate if gate > 0 else 0.0
        ladder, noise_filtered = _apply_confidence_gate(ladder, gate_threshold)

        # 5.6) 低置信自适应补召回（Adaptive/Reliable RAG 思想，纯规则实现）：
        # 证据条数不足或最高分过低时，扩大召回深度重筛一次；仅在确有增益时采用。
        adaptive_recall = False
        adaptive_reason = ""
        adaptive_gain = 0
        min_evidence = getattr(settings, "ADAPTIVE_RECALL_MIN_EVIDENCE", 2)
        score_threshold = getattr(settings, "ADAPTIVE_RECALL_SCORE_THRESHOLD", 0.20)
        needs, reason = _needs_adaptive_recall(
            ladder, k, min_evidence=min_evidence, score_threshold=score_threshold
        )
        if needs and vector_ok and getattr(settings, "ADAPTIVE_RECALL_ENABLED", True):
            try:
                retry, threshold2, noise2, stage = await self._adaptive_recall_round(
                    expanded=expanded,
                    sparse_query=sparse_query,
                    paper_ids=list(paper_ids) if paper_ids else None,
                    settings=settings,
                    anchor=anchor,
                    vec=vec,
                    reason=reason,
                    stages=stages,
                )
                stages.append(stage)
            except Exception as exc:  # noqa: BLE001 - 补召回失败沿用首轮
                logger.warning("adaptive_recall_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                obs.degrade("adaptive_recall_failed", fallback="first_round",
                            error=type(exc).__name__)
                stages.append(StageInfo(
                    name="adaptive_recall", elapsed_ms=0,
                    detail=f"补召回失败，沿用首轮：{type(exc).__name__}",
                ))
                retry, threshold2, noise2 = [], gate_threshold, noise_filtered
            increased = len(retry) > len(ladder)
            higher_top = bool(retry) and retry[0].rerank_score > max_score and len(retry) >= len(ladder)
            if increased or higher_top:
                adaptive_gain = len(retry) - len(ladder)
                ladder, gate_threshold, noise_filtered = retry, threshold2, noise2
                adaptive_recall, adaptive_reason = True, reason
                obs.degrade("low_confidence_recall", fallback="deeper_reretrieval",
                            reason_text=reason[:160])

        hits = ladder[:k]
        stages.append(StageInfo(
            name="rerank",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=f"{self.c.reranker.name} → {len(hits)} evidences"
            + (f"；门控丢弃 {noise_filtered} 条噪声候选" if noise_filtered else "")
            + (f"；自适应补召回 +{adaptive_gain} 条" if adaptive_recall else ""),
        ))

        # 检索过程本身也留痕：没有 LLM 时，这条记录就是链路可复现的主要证据
        self.c.devlog.record(
            "retrieve",
            provider=f"{self.c.embedder.name}+{self.c.reranker.name}",
            model=f"{getattr(self.c.embedder, '_model_name', self.c.embedder.name)}",
            prompt=f"[Retrieve] {query}" + (f" → 扩展：{sparse_query}" if sparse_query != query else ""),
            output="\n".join(
                f"#{i + 1} score={h.rerank_score or h.fused_score:.4f} "
                f"[{h.chunk.element_type.value}] p{h.chunk.page} {h.chunk.text[:120]}"
                for i, h in enumerate(hits)
            )
            or "(no hits)",
            elapsed_ms=sum(s.elapsed_ms for s in stages),
            tags=["online", "retrieve"],
        )

        # 结构化检索事件：召回条数、精排分阶梯、门控与降级都在这里，
        # 与 devlog 的「检索全文留痕」互补——这里可以被聚合、可以被告警。
        obs.emit(
            "retrieval",
            query=query[:200],
            mode=mode,
            dense_hits=len(dense),
            sparse_hits=len(sparse),
            fused=len(fused),
            candidates=len(ladder),
            hits=len(hits),
            rerank_scores=[round(float(h.rerank_score), 4) for h in ladder[:8]],
            top_rerank_score=round(float(max_score), 4),
            gate_threshold=round(float(gate_threshold), 4),
            noise_filtered=noise_filtered,
            adaptive_recall=adaptive_recall,
            adaptive_reason=adaptive_reason[:160],
            adaptive_gain=adaptive_gain,
            hyde_enabled=bool(hyde_document),
            l0_kept=int(l0_report.get("kept_papers", 0) or 0) if l0_report else 0,
            feedback_terms=len(feedback_terms),
            vector_ok=vector_ok,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )

        return RetrievalOutcome(
            hits=hits,
            stages=stages,
            query_used=query,
            expand_terms=list(lex_hits),
            expanded_query=sparse_query,
            candidates=ladder,
            noise_filtered=noise_filtered,
            gate_threshold=gate_threshold,
            adaptive_recall=adaptive_recall,
            adaptive_reason=adaptive_reason,
            adaptive_gain=adaptive_gain,
            feedback_terms=feedback_terms,
            hyde_enabled=bool(hyde_document),
            hyde_document=hyde_document,
            retrieval_mode=mode,
            l0_route=l0_report,
        )

    def _doc_of(self, hit: Hit, *, parent_map: dict[str, Chunk] | None = None) -> str:
        """精排用的候选文档：正文 + 章节/论文/父块上下文。

        借鉴 Contextual Retrieval（RAGFlow DeepDoc / Anthropic 同类思路）：
        CrossEncoder 只看到孤立子块时会误判——比如「它提升了 3.2%」脱离了
        「论文《X》第 4 节 · 评价指标」就没有判别力。把已结构化的元数据
        （章节路径、论文标题、父块首句）拼进候选，等于把现成的上下文还给精排，
        不改变召回集合与顺序，只在真 reranker 下影响相关性分数。

        降级模式下 reranker 是 PassthroughReranker（分数按位置算、不看内容），
        因此这里增强的文本对降级链路零影响——行为保持一致。
        """
        c = hit.chunk
        parts: list[str] = []
        title = self.c.papers.get(c.paper_id)
        if title is not None and getattr(title, "title", ""):
            parts.append(f"论文《{title.title}》")
        if c.section_path:
            parts.append(f"章节：{c.section_path}")
        if parent_map and c.parent_chunk_id:
            parent = parent_map.get(c.parent_chunk_id)
            if parent is not None and parent.text:
                parts.append(f"上下文：{parent.text[:240]}")
        prefix = f"[{c.element_type.value}] "
        header = " · ".join(parts)
        return f"{prefix}{header}\n{c.text[:1200]}" if header else f"{prefix}{c.text[:1200]}"


def _rrf(dense: list[tuple[str, float]], sparse: list[tuple[str, float]], k: int = 60):
    scores: dict[str, float] = {}
    for rank, (cid, _) in enumerate(dense, start=1):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    for rank, (cid, _) in enumerate(sparse, start=1):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def _rrf_multi(lists: list[list[tuple[str, float]]], k: int = 60):
    """按名次融合任意多路召回（每路内部已按相关性降序）。

    只取 chunk_id、忽略各路原始分数——与 _rrf 一致的口径：不同召回路的
    分数不可直接比较（稠密余弦 vs 相似度），RRF 用名次规避了这个难题。
    同一 cid 在多路命中会累加权重，天然实现「多视角都认可的证据更靠前」。
    """
    scores: dict[str, float] = {}
    for one in lists:
        for rank, (cid, _) in enumerate(one, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def _diversify_by_paper(
    fused: list[tuple[str, float]], chunk_map: dict[str, Chunk]
) -> list[tuple[str, float]]:
    """按论文轮询交织融合结果。

    多篇论文库里，若两篇内容相近（同方向工作），融合排序会被单篇霸榜，
    另一篇的证据永远进不了候选——跨论文对比题因此全军覆没（评测实测）。
    轮询交织保证每篇论文都有机会进入候选；单篇查询时分组数为 1，顺序不变。
    """
    groups: dict[str, list[tuple[str, float]]] = {}
    for cid, score in fused:
        chunk = chunk_map.get(cid)
        if chunk is None:
            continue
        groups.setdefault(chunk.paper_id, []).append((cid, score))
    if len(groups) <= 1:
        return fused
    out: list[tuple[str, float]] = []
    for round_idx in range(max(len(v) for v in groups.values())):
        for items in groups.values():
            if round_idx < len(items):
                out.append(items[round_idx])
    return out


def _rank_of(pairs: list[tuple[str, float]], cid: str) -> int | None:
    for i, (c, _) in enumerate(pairs, start=1):
        if c == cid:
            return i
    return None


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _mmr_rerank(
    fused: list[tuple[str, float]],
    chunk_map: dict[str, Chunk],
    *,
    lamb: float = MMR_LAMBDA,
    max_items: int = RERANK_CANDIDATES,
) -> list[tuple[str, float]]:
    """相关性 + 多样性联合排序（Dartboard Retrieval 的轻量规则版）。

    已有的 _diversify_by_paper 只解决「单篇论文霸榜」；这里再解决「同一段话的
    近似块霸榜」：用 BM25 分词后的 Jaccard 作冗余惩罚，逐轮挑
        MMR = λ × 归一化 RRF 分 − (1−λ) × 与已选块的最大相似度
    纯规则、零模型调用，Passthrough 降级链路同样可用。
    """
    if not fused:
        return []
    lamb = min(1.0, max(0.0, lamb))
    if len(fused) == 1 or lamb >= 1.0 or lamb <= 0.0:
        return fused[:max_items]

    scores = [score for _, score in fused]
    lo, hi = min(scores), max(scores)
    span = hi - lo

    remaining: list[tuple[str, float, float, set[str], int]] = []
    for idx, (cid, score) in enumerate(fused):
        chunk = chunk_map.get(cid)
        if chunk is None:
            continue
        norm = (score - lo) / span if span > 0 else 1.0
        toks = set(tokenize(f"{chunk.section_path} {chunk.text[:MMR_TEXT_CHARS]}"))
        remaining.append((cid, score, norm, toks, idx))
    if not remaining:
        return []

    selected: list[tuple[str, float, float, set[str], int]] = []
    while remaining and len(selected) < max_items:
        best = None
        best_key: tuple[float, float, int] | None = None
        for item in remaining:
            _, _, norm, toks, idx = item
            redundancy = max((_jaccard(toks, s[3]) for s in selected), default=0.0)
            mmr = lamb * norm - (1.0 - lamb) * redundancy
            key = (mmr, norm, -idx)  # 同分时保序，避免结果随 dict 顺序漂移
            if best_key is None or key > best_key:
                best, best_key = item, key
        if best is None:
            break
        selected.append(best)
        remaining.remove(best)

    return [(cid, score) for cid, score, _, _, _ in selected]


def _apply_confidence_gate(
    ladder: list[Hit], gate_threshold: float
) -> tuple[list[Hit], int]:
    """丢弃精排分低于阈值的噪声候选；阈值=0 表示关闭门控。

    门控后若全部被丢（极端情况），保留头部 1 条，避免证据完全为空导致模型无锚点。
    """
    if gate_threshold <= 0 or not ladder:
        return ladder, 0
    gated = [h for h in ladder if h.rerank_score >= gate_threshold]
    noise_filtered = len(ladder) - len(gated)
    return (gated or ladder[:1]), noise_filtered


def _needs_adaptive_recall(
    gated: list[Hit], k: int, *, min_evidence: int = 2, score_threshold: float = 0.20
) -> tuple[bool, str]:
    """判断是否低置信：证据过少或最高精排分过低。原因写进 trace，便于复盘。"""
    if not gated:
        return True, "置信门控后无可用证据"
    need = max(1, min(k, min_evidence))
    if len(gated) < need:
        return True, f"门控后仅 {len(gated)} 条证据，少于 {need} 条"
    top = max((h.rerank_score for h in gated), default=0.0)
    if score_threshold > 0 and top < score_threshold:
        return True, f"最高精排分 {top:.3f} 低于低置信阈值 {score_threshold:.3f}"
    return False, ""


TEXT_MARKER_RE = re.compile(r"^\[(figure|table|formula)\]\s*", re.I)


def to_evidence(
    hit: Hit,
    idx: int,
    *,
    paper_title: str = "",
    parent_text: str = "",
    element: Element | None = None,
) -> Evidence:
    """把命中结果转成可展示证据：引用信息 + 原文 + 表格 HTML + 公式 LaTeX + 图片地址。"""
    c = hit.chunk
    return Evidence(
        evidence_id=f"E{idx}",
        citation_ref=f"[E{idx}]",
        paper_id=c.paper_id,
        paper_title=paper_title,
        element_type=c.element_type.value,
        page=c.page,
        section=c.section_path,
        figure_no=c.figure_no,
        text=TEXT_MARKER_RE.sub("", c.text).strip(),
        html=(element.html if element else "")[:8000],
        latex=(element.latex if element else "")[:2000],
        image_url=(element.image_url if element else c.image_url),
        score=round(hit.rerank_score or hit.fused_score, 5),
    )


__all__ = ["RetrievalService", "RetrievalOutcome", "to_evidence"]
