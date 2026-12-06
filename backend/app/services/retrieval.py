"""在线检索：稠密向量 + BM25 双路召回 → RRF 融合 → CrossEncoder 精排。"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

from app.domain.entities import Chunk, Element, ElementType, Hit
from app.pipelines.lexicon import expand_query
from app.pipelines.query_plan import classify_intent, multi_query_views
from app.services.container import Container
from app.schemas.chat import Evidence, StageInfo

RERANK_CANDIDATES = 40

# 查询里出现的图/表/公式引用：用来触发"正文分析句 + 原图 + caption"三件套联动召回
_ANCHOR_Q_RE = re.compile(
    r"(?:figure|fig\.?|图)\s*(\d+[a-zA-Z]?)|"
    r"(?:table|tab\.?|表)\s*(\d+[a-zA-Z]?)|"
    r"(?:eq(?:uation)?|公式)\s*(\d+[a-zA-Z]?)",
    re.I,
)


def _detect_anchor(query: str):
    """从问题中识别图/表/公式编号引用，如 'Figure 3' / '表 2' / 'Eq.4'。"""
    m = _ANCHOR_Q_RE.search(query or "")
    if not m:
        return None
    if m.group(1):
        return ("fig", m.group(1))
    if m.group(2):
        return ("table", m.group(2))
    if m.group(3):
        return ("eq", m.group(3))
    return None


def _anchor_surface(kind: str, number: str) -> str:
    if kind == "fig":
        return f"figure {number} fig {number}"
    if kind == "table":
        return f"table {number}"
    return f"equation {number} formula {number}"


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


class RetrievalService:
    def __init__(self, container: Container) -> None:
        self.c = container

    async def retrieve(
        self, query: str, paper_ids: list[str] | None = None, top_k: int | None = None
    ) -> RetrievalOutcome:
        settings = self.c.settings
        k = top_k or settings.RERANK_TOP_K
        stages: list[StageInfo] = []

        # 0) 中英双语查询扩展（中文用户 × 英文论文库的跨语言桥接）
        expanded, lex_hits = expand_query(query)

        # 0.5) 交叉引用锚点：问题提到某张图/表/公式时，注入锚点同义词，
        # 让"正文分析句 + 原图 + caption"三件套都能被召回（普通 RAG 常只召回 caption）
        anchor = _detect_anchor(query)
        if anchor:
            kind, number = anchor
            ak = f"{kind}{number}"
            expanded = f"{expanded} {_anchor_surface(kind, number)}"
            stages.append(
                StageInfo(name="anchor_link", elapsed_ms=0,
                          detail=f"检测到引用锚点 {kind} {number}，联动正文分析句+原图+caption")
            )
        else:
            ak = ""

        if lex_hits:
            stages.append(
                StageInfo(name="query_expand", elapsed_ms=0,
                          detail=f"双语扩展：{'、'.join(lex_hits[:6])}")
            )

        # 1) 稠密向量召回
        t = time.perf_counter()
        vec = await self.c.embedder.embed_one(expanded)
        dense = await asyncio.to_thread(
            self.c.vector.search, vec, settings.TOP_K_DENSE, list(paper_ids) if paper_ids else None
        )
        stages.append(StageInfo(name="dense_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
                                detail=f"{len(dense)} hits"))

        # 1.5) 多查询扩展（Multi-Query Retrieval，借鉴 CORTEX/LightRAG）：
        # 复杂/跨论文问题按概念维度生成互补视角，各自独立召回后按 RRF 并入 dense。
        # 简单问题不触发（multi_query_views 返回空），降级模式因是纯词典规则同样可用。
        views = multi_query_views(query, classify_intent(query))
        if views:
            view_vecs = await self.c.embedder.embed(views)
            view_results = await asyncio.gather(*[
                asyncio.to_thread(
                    self.c.vector.search, v, settings.TOP_K_DENSE,
                    list(paper_ids) if paper_ids else None,
                )
                for v in view_vecs
            ])
            # 把每个视角当作一条独立召回路，RRF 融合进 dense（去重后仍按相关性排序）。
            # 截断回 TOP_K_DENSE：保持稠密路召回深度语义一致，避免多视角把候选池放大数倍，
            # 也让下游 _rank_of 给出的 dense_rank 落在稳定区间。
            merged = _rrf_multi([dense] + list(view_results), k=settings.RRF_K)
            dense = merged[:settings.TOP_K_DENSE]
            stages.append(StageInfo(
                name="multi_query", elapsed_ms=0,
                detail=f"{len(views)} 视角扩展并入 dense：{'、'.join(views)}",
            ))

        # 2) BM25 稀疏召回
        t = time.perf_counter()
        sparse = await asyncio.to_thread(
            self.c.bm25.search, expanded, settings.TOP_K_SPARSE, list(paper_ids) if paper_ids else None
        )
        stages.append(StageInfo(name="bm25_recall", elapsed_ms=int((time.perf_counter() - t) * 1000),
                                detail=f"{len(sparse)} hits"))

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
        if anchor:
            boosted: list[tuple[str, float]] = []
            for cid, score in fused:
                chunk = chunk_map.get(cid)
                hit = False
                if chunk is not None:
                    if ak in (chunk.ref_anchors or []):
                        hit = True
                    if anchor[0] == "fig" and chunk.figure_no == anchor[1]:
                        hit = True
                    if anchor[0] == "table" and chunk.table_no == anchor[1]:
                        hit = True
                boosted.append((cid, score + (0.25 if hit else 0.0)))
            fused = sorted(boosted, key=lambda x: x[1], reverse=True)

        candidates: list[Hit] = []
        for rank, (cid, score) in enumerate(fused[:RERANK_CANDIDATES], start=1):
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

        # 5) CrossEncoder 精排：取回完整阶梯，前 k 条作为最终证据
        t = time.perf_counter()
        ladder: list[Hit] = []
        if candidates:
            # 父块上下文只取一次，供上下文增强精排复用（生成侧仍会再取，互不干扰）
            parent_ids = [h.chunk.parent_chunk_id for h in candidates if h.chunk.parent_chunk_id]
            parent_map = self.c.papers.get_chunks(parent_ids) if parent_ids else {}
            docs = [self._doc_of(h, parent_map=parent_map) for h in candidates]
            ranked = await self.c.reranker.rerank(expanded, docs, len(candidates))
            ladder = [candidates[i] for i, _ in ranked]
            for score, hit in zip([s for _, s in ranked], ladder):
                hit.rerank_score = score

        # 5.5) 置信门控：精排分低于「最高分 × 门控比」的噪声候选直接丢弃（不送 VLM/生成），
        # 降低普通 RAG 因无门控而把无关段落强行拼进答案的风险
        gate = settings.EVIDENCE_CONFIDENCE_GATE
        max_score = max((h.rerank_score for h in ladder), default=0.0)
        gate_threshold = max_score * gate if gate > 0 else 0.0
        ladder, noise_filtered = _apply_confidence_gate(ladder, gate_threshold)
        hits = ladder[:k]
        stages.append(StageInfo(
            name="rerank",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=f"{self.c.reranker.name} → {len(hits)} evidences"
            + (f"；门控丢弃 {noise_filtered} 条噪声候选" if noise_filtered else ""),
        ))

        # 检索过程本身也留痕：没有 LLM 时，这条记录就是链路可复现的主要证据
        self.c.devlog.record(
            "retrieve",
            provider=f"{self.c.embedder.name}+{self.c.reranker.name}",
            model=f"{getattr(self.c.embedder, '_model_name', self.c.embedder.name)}",
            prompt=f"[Retrieve] {query}" + (f" → 扩展：{expanded}" if expanded != query else ""),
            output="\n".join(
                f"#{i + 1} score={h.rerank_score or h.fused_score:.4f} "
                f"[{h.chunk.element_type.value}] p{h.chunk.page} {h.chunk.text[:120]}"
                for i, h in enumerate(hits)
            )
            or "(no hits)",
            elapsed_ms=sum(s.elapsed_ms for s in stages),
            tags=["online", "retrieve"],
        )

        return RetrievalOutcome(
            hits=hits,
            stages=stages,
            query_used=query,
            expand_terms=list(lex_hits),
            expanded_query=expanded,
            candidates=ladder,
            noise_filtered=noise_filtered,
            gate_threshold=gate_threshold,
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
