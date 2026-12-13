"""在线生成：查询改写 → 证据组装 → 图送 VLM → 带引用生成。

所有对外输出都带引用溯源，证据不足时明确说"证据中未提及"，不编造。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from app.core import observability as obs
from app.core.logging import get_logger
from app.core.fingerprint import build_config_fingerprint, short_line as fingerprint_line
from app.core.profiles import profile_report
from app.domain.entities import Element, ElementType
from app.pipelines.agentic import (
    AGENTIC_PROMPT_VERSION,
    build_sufficiency_messages,
    parse_sufficiency,
)
from app.pipelines.citation_check import validate_citations
from app.pipelines.chunking import estimate_tokens
from app.pipelines.context_compression import compress_blocks
from app.pipelines.evidence_capsule import (
    CAPSULE_SCHEMA,
    build_capsule,
    capsule_path,
    load_capsule,
    save_capsule,
    summary_line as capsule_summary,
    verify_capsule,
)
from app.pipelines.contextual_summary import (
    CONTEXTUAL_SUMMARY_VERSION,
    select_summaries,
    summarize_blocks,
    summary_line as rcs_summary,
)
from app.pipelines.no_retrieve import DIRECT_ANSWER, decide_retrieval
from app.pipelines.conflict import detect_conflicts, format_conflict_hint
from app.pipelines.evidence_grading import (
    GRADING_PROMPT_VERSION,
    build_grading_messages,
    filter_irrelevant,
    parse_grading,
)
from app.pipelines.claim_check import (
    check_claims,
    summary_line as claims_summary,
    to_report as claims_report,
)
from app.pipelines.faithfulness import (
    build_faithfulness_messages,
    parse_faithfulness,
    to_report as faithfulness_report,
)
from app.pipelines.typed_answer import (
    build_typed_answer,
    summary_line as fields_summary,
    to_report as fields_report,
)
from app.pipelines.reflexion import (
    ReflexionVerdict,
    build_reflexion_messages,
    parse_reflexion,
    to_report as reflexion_report,
)
from app.pipelines.source_tagging import (
    summary_line as source_tags_summary,
    tag_evidence_sources,
)
from app.pipelines.prompts import (
    PROMPT_VERSION,
    build_answer_messages,
    build_rewrite_messages,
    build_vlm_figure_messages,
    get_preset,
)
from app.pipelines.query_plan import (
    adaptive_evidence_budget,
    adaptive_top_k,
    classify_intent,
    plan_sub_queries,
)
from app.repositories.bm25_repo import tokenize
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    Citation,
    Evidence,
    RetrievalTrace,
    StageInfo,
    TraceCandidate,
)
from app.services.container import Container, asset_path
from app.services.retrieval import RetrievalOutcome, RetrievalService, to_evidence

logger = get_logger(__name__)

REF_RE = re.compile(r"\[E(\d+)\]")
MAX_PARENT_CONTEXT = 900
MAX_TABLE_HTML = 2500
FIG_NO_Q_RE = re.compile(r"(?:figure|fig\.?|图)\s*(\d+[a-zA-Z]?)", re.I)


def _figure_relevance(question: str, ev: Evidence) -> float:
    """问题词面 + 图号命中打分：纯规则、无模型，降级模式同样可用。"""
    q_tokens = set(tokenize(question or ""))
    if not q_tokens:
        return 0.0
    hay = " ".join([ev.text or "", ev.section or "", ev.paper_title or "", f"figure {ev.figure_no or ''}"])
    hit = set(tokenize(hay))
    score = len(q_tokens & hit) / len(q_tokens)
    m = FIG_NO_Q_RE.search(question or "")
    if m and ev.figure_no == m.group(1):
        score += 1.0  # 明确点名 Figure 3 时，图号命中优先于泛词重叠
    return score


def _select_figures(
    evidences: list[Evidence], question: str, cap: int
) -> list[tuple[Evidence, float]]:
    """按相关性挑图；无正向命中时退回原文顺序的前几张，保持旧行为可复现。"""
    candidates = [e for e in evidences if e.element_type == "figure"]
    if not candidates or cap <= 0:
        return []
    scored = [(_figure_relevance(question, e), e) for e in candidates]
    ranked = sorted(scored, key=lambda x: (-x[0], candidates.index(x[1])))
    positive = [(e, s) for s, e in ranked if s > 0]
    chosen = positive[:cap] if positive else [(e, s) for s, e in scored[:cap]]
    return chosen


def _merge_hits(primary, secondary) -> list:
    """二次检索结果优先，按 chunk_id 去重，避免同一证据重复编号。"""
    out = []
    seen: set[str] = set()
    for hit in list(primary) + list(secondary):
        cid = hit.chunk.chunk_id
        if cid in seen:
            continue
        seen.add(cid)
        out.append(hit)
    return out


@dataclass
class Prepared:
    question: str
    rewritten: str
    evidences: list[Evidence] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)
    stages: list[StageInfo] = field(default_factory=list)
    messages: list = field(default_factory=list)
    trace: RetrievalTrace | None = None
    conflicts: list[dict] = field(default_factory=list)
    refused: bool = False
    refusal_reason: str = ""
    grading: dict = field(default_factory=dict)
    # RCS 语境化摘要（借鉴 paper-qa）：报告用于审计「谁被裁了、为什么」，
    # key_sentences 只做筛选与提示，**不改写证据原文**，否则 citation_check 逐字校验会失效。
    rcs: dict = field(default_factory=dict)
    key_sentences: dict[str, list[str]] = field(default_factory=dict)
    # 证据来源标记：哪条结论是看图得出的、哪条只是图注文字
    source_tags: dict = field(default_factory=dict)
    # 免检索：问候/元问题直接给确定性回复，不走检索与生成
    direct_answer: str = ""
    # 运行期降级：stub 之外的真实故障（LLM 超时/401/429）走了证据摘录兜底。
    # 与 llm.is_stub 区分开，响应里必须如实标 degraded，不能假装模型生成。
    runtime_degraded: bool = False
    runtime_degraded_reason: str = ""


class GenerationService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.retrieval = RetrievalService(container)
        self._element_cache: dict[str, dict[str, Element]] = {}
        # 配置指纹在进程内算一次即可：settings 在同一容器生命周期里不变，
        # 每请求重算是纯浪费（43 项 json + sha256 虽然只有几十微秒，但没必要）
        self._fingerprint: dict | None = None

    @property
    def config_fingerprint(self) -> dict:
        """当前生效检索参数的稳定指纹。口径可比性的唯一判据。"""
        if self._fingerprint is None:
            self._fingerprint = build_config_fingerprint(self.c.settings)
        return self._fingerprint

    def _compress_context(
        self, blocks: list[str], query: str, stages: list[StageInfo]
    ) -> list[str]:
        """句子级压缩：先筛相关句，再交给 _fit_budget 做 token 截断。"""
        settings = self.c.settings
        enabled = getattr(settings, "CONTEXT_COMPRESSION_ENABLED", True)
        max_sents = getattr(settings, "CONTEXT_COMPRESSION_MAX_SENTENCES", 6)
        new_blocks, report = compress_blocks(
            blocks, query, max_sentences=max_sents, enabled=enabled
        )
        stages.append(StageInfo(
            name="context_compression", elapsed_ms=0,
            detail=(
                f"{report['version']}: 审 {report['checked']} 条 / 压缩 {report['compressed']} 条"
                f"（保留 {report['kept_sentences']} 句）；仅缩 prompt 文本，证据原文不变"
                if enabled else "已关闭 → 跳过句子级压缩"
            ),
        ))
        return new_blocks

    # ------------------------------------------------------------------ 准备
    async def _prepare(self, req: ChatRequest) -> Prepared:
        stages: list[StageInfo] = []

        # 0-) 免检索判断（OpenViking 0-query 分支）：问候/元问题直接确定性回复，
        # 不烧 embedding/BM25/精排；有对话历史时保守跳过此判断。
        decision = decide_retrieval(
            req.question,
            enabled=getattr(self.c.settings, "NO_RETRIEVE_ENABLED", True),
            history_len=len(req.history),
        )
        if decision.skip:
            stages.append(StageInfo(name="no_retrieve", elapsed_ms=0, detail=decision.reason))
            return Prepared(
                question=req.question,
                rewritten=req.question,
                stages=stages,
                direct_answer=DIRECT_ANSWER,
            )

        # 0) 查询意图识别 → 决定召回深度与证据 token 预算（自适应检索，非固定参数）
        intent = classify_intent(req.question)
        top_k = adaptive_top_k(intent, self.c.settings.RERANK_TOP_K)
        budget = adaptive_evidence_budget(intent, self.c.settings.EVIDENCE_TOKEN_BUDGET)
        stages.append(
            StageInfo(
                name="query_plan",
                elapsed_ms=0,
                detail=f"意图 {intent} → topK={top_k} / 证据预算 {budget} tokens",
            )
        )

        # 1) 查询改写（多轮指代消解）
        t = time.perf_counter()
        rewritten = req.question
        if not self.c.llm.is_stub and req.history:
            rewritten = await self._rewrite(req)
        stages.append(
            StageInfo(
                name="query_rewrite",
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=rewritten if rewritten != req.question else "无需改写",
            )
        )

        # 2) 检索（召回深度随意图自适应）
        outcome = await self.retrieval.retrieve(rewritten, req.paper_ids, top_k=top_k)
        stages.extend(outcome.stages)

        # 3) 证据组装（父块上下文扩展 + 句子级压缩 + 自适应 token 预算控制）
        t = time.perf_counter()
        evidences = self._build_evidences(outcome.hits)
        blocks = [self._evidence_block(i, e) for i, e in enumerate(evidences, start=1)]
        blocks = self._compress_context(blocks, rewritten, stages)
        blocks, omitted, compressed = _fit_budget(blocks, budget)
        stages.append(
            StageInfo(
                name="evidence",
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=_evidence_detail(evidences, blocks, omitted, compressed),
            )
        )

        # 3.2) Agentic 证据充分性门禁：不足时改写查询二次检索并合并证据
        rewritten, outcome, evidences, blocks = await self._agentic_refine(
            req=req,
            rewritten=rewritten,
            outcome=outcome,
            evidences=evidences,
            blocks=blocks,
            budget=budget,
            top_k=top_k,
            stages=stages,
        )

        # 3.3) 逐条证据分级：剔除 irrelevant；全部剔除则拒答，不调用生成模型
        evidences, blocks, grading = await self._grade_evidences(
            req.question, evidences, blocks, stages
        )

        # 3.4) RCS 语境化摘要（借鉴 paper-qa）：逐块打分 + cutoff 筛选 + 最终来源数上限。
        # 放在分级之后：分级管「相不相关」（语义档位），RCS 管「给几条」（阈值与数量），
        # 两者都不改 [E*] 编号，也不造出拒答。
        evidences, blocks, rcs_report, key_sentences = self._apply_contextual_summary(
            req.question, evidences, blocks, stages
        )

        refused = bool(getattr(self.c.settings, "REFUSAL_GATE_ENABLED", True)) and not evidences
        refusal_reason = ""
        if refused:
            refusal_reason = "召回与筛选后没有可用证据，无法给出有出处的回答"
            stages.append(
                StageInfo(name="refusal_gate", elapsed_ms=0, detail=refusal_reason)
            )

        # 3.5) 证据冲突检测（多篇论文结论/指标不一致时显式提示，不静默融合）
        conflicts = detect_conflicts(evidences)
        if conflicts:
            stages.append(
                StageInfo(
                    name="conflict_check",
                    elapsed_ms=0,
                    detail=f"检测到 {len(conflicts)} 处跨论文冲突，已在回答中显式提示",
                )
            )

        # 4) 图证据送 VLM 做视觉校验（按问题相关性动态选图）
        t = time.perf_counter()
        selected = await self._enrich_figures(evidences, rewritten)
        score_text = "、".join(f"{e.figure_no or 'E'}:{s:.2f}" for e, s in selected)
        stages.append(
            StageInfo(
                name="vlm_figure",
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=(
                    f"{len(selected)} figures read by {self.c.vlm.model}；"
                    f"选择依据=问题词面重合+图号命中"
                    + (f"（{score_text}）" if score_text else "")
                ),
            )
        )

        # 4.1) 证据来源标记：必须在 VLM 读图之后算，否则 figure_image 与 figure_caption
        # 分不开——两者的差别正是「结论有没有真的用到图」。
        source_tags = self._tag_sources(evidences, stages)

        preset_meta = get_preset(req.preset)
        preset_addendum = preset_meta.answer_addendum if preset_meta else ""
        conflict_hint = format_conflict_hint(conflicts)
        if conflict_hint:
            preset_addendum = f"{preset_addendum}\n\n{conflict_hint}" if preset_addendum else conflict_hint
        messages = build_answer_messages(req.question, blocks, preset_addendum=preset_addendum)
        trace = self._build_trace(req, rewritten, outcome, intent, top_k, evidences, budget, blocks)
        return Prepared(
            question=req.question,
            rewritten=rewritten,
            evidences=evidences,
            blocks=blocks,
            stages=stages,
            messages=messages,
            trace=trace,
            conflicts=[c.model_dump() for c in conflicts],
            refused=refused,
            refusal_reason=refusal_reason,
            grading=grading,
            rcs=rcs_report,
            key_sentences=key_sentences,
            source_tags=source_tags,
        )

    def _build_trace(
        self,
        req: ChatRequest,
        rewritten: str,
        outcome,
        intent: str,
        top_k: int,
        evidences: list[Evidence],
        budget: int = 0,
        blocks: list[str] | None = None,
    ) -> RetrievalTrace:
        """把检索全过程摊开：原始问题 → 改写 → 扩展 → 子查询 → 候选阶梯 → 选中证据。"""
        titles = []
        for pid in req.paper_ids:
            paper = self.c.papers.get(pid)
            if paper and paper.title:
                titles.append(paper.title)

        candidates: list[TraceCandidate] = []
        gate = outcome.gate_threshold or 0.0
        # 编号是按 hits 顺序生成的（_build_evidences 就是这么编的），这里用 chunk_id 反查。
        # 不能拿候选下标硬配：证据经分级 / RCS / 预算裁剪后会变短变序，
        # 按下标猜会打出「明明被裁掉、却仍标为已入选」的假象。
        ref_by_chunk = {
            hit.chunk.chunk_id: f"E{i}"
            for i, hit in enumerate(getattr(outcome, "hits", []), start=1)
        }
        alive_refs = {e.citation_ref.strip("[]") for e in evidences}
        for hit in outcome.candidates:
            ref = ref_by_chunk.get(hit.chunk.chunk_id, "")
            selected = bool(ref) and ref in alive_refs
            candidates.append(
                TraceCandidate(
                    chunk_id=hit.chunk.chunk_id,
                    paper_id=hit.chunk.paper_id,
                    paper_title=self._paper_title(hit.chunk.paper_id),
                    page=hit.chunk.page,
                    element_type=hit.chunk.element_type.value,
                    figure_no=hit.chunk.figure_no,
                    evidence_id=ref if selected else "",
                    dense_rank=hit.dense_rank,
                    sparse_rank=hit.sparse_rank,
                    fused_score=round(hit.fused_score, 6),
                    rerank_score=round(hit.rerank_score, 6),
                    maxsim_score=round(getattr(hit, "maxsim_score", 0.0), 6),
                    final_score=round(getattr(hit, "final_score", 0.0), 6),
                    selected=selected,
                    below_gate=gate > 0 and hit.rerank_score < gate,
                    preview=hit.chunk.text[:120],
                )
            )
        return RetrievalTrace(
            original_query=req.question,
            rewritten_query=rewritten,
            expanded_query=outcome.expanded_query,
            expand_terms=outcome.expand_terms,
            sub_queries=plan_sub_queries(req.question, titles),
            intent=intent,
            top_k=top_k,
            evidence_budget=budget,
            evidence_tokens=sum(estimate_tokens(b) for b in (blocks or [])),
            noise_filtered=outcome.noise_filtered,
            gate_threshold=round(outcome.gate_threshold, 6),
            adaptive_recall=getattr(outcome, "adaptive_recall", False),
            adaptive_reason=getattr(outcome, "adaptive_reason", ""),
            adaptive_gain=getattr(outcome, "adaptive_gain", 0),
            feedback_terms=list(getattr(outcome, "feedback_terms", [])),
            retrieval_mode=getattr(outcome, "retrieval_mode", "thinking"),
            l0_route=getattr(outcome, "l0_route", {}),
            profile=profile_report(self.c.settings),
            config_fingerprint=self.config_fingerprint,
            candidates=candidates,
        )

    async def _rewrite(self, req: ChatRequest) -> str:
        history = [(h.role.value, h.content) for h in req.history]
        msgs = build_rewrite_messages(req.question, history)
        try:
            result = await self.c.llm.chat(msgs, temperature=0.0, max_tokens=120)
            obs.add_tokens(result.usage)
            text = result.text.strip().strip('"').strip("'")
            self.c.devlog.record(
                "rewrite",
                provider=result.provider,
                model=result.model,
                messages=[m.to_log() for m in msgs],
                output=text,
                elapsed_ms=result.elapsed_ms,
                tags=["online", "rewrite", PROMPT_VERSION],
            )
            return text or req.question
        except Exception as exc:  # noqa: BLE001 - 改写失败直接用原问题
            logger.warning("rewrite_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("llm_rewrite_failed", fallback="original_question",
                        error=type(exc).__name__)
            return req.question

    async def _agentic_refine(
        self,
        *,
        req: ChatRequest,
        rewritten: str,
        outcome: RetrievalOutcome,
        evidences: list[Evidence],
        blocks: list[str],
        budget: int,
        top_k: int,
        stages: list[StageInfo],
    ) -> tuple[str, RetrievalOutcome, list[Evidence], list[str]]:
        """LLM 审证据：不足则改写查询二次检索；任何异常都退回原结果。"""
        enabled = getattr(self.c.settings, "AGENTIC_SUFFICIENCY_ENABLED", True)
        if self.c.llm.is_stub or not enabled:
            stages.append(StageInfo(
                name="agentic_gate", elapsed_ms=0,
                detail="stub/已关闭 → 跳过证据充分性判断",
            ))
            return rewritten, outcome, evidences, blocks

        t = time.perf_counter()
        try:
            msgs = build_sufficiency_messages(req.question, blocks)
            result = await self.c.llm.chat(
                msgs, temperature=0.0, max_tokens=300, json_mode=True
            )
            obs.add_tokens(result.usage)
            verdict = parse_sufficiency(result.text)
            self.c.devlog.record(
                "agentic_gate",
                provider=result.provider,
                model=result.model,
                messages=[m.to_log() for m in msgs],
                output=result.text,
                elapsed_ms=result.elapsed_ms,
                tags=["online", "agentic", AGENTIC_PROMPT_VERSION],
            )
        except Exception as exc:  # noqa: BLE001 - 增强信号不能打断回答
            logger.warning("agentic_gate_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("agentic_gate_failed", fallback="keep_first_round",
                        error=type(exc).__name__)
            stages.append(StageInfo(
                name="agentic_gate", elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=f"判定调用失败，沿用原证据：{type(exc).__name__}",
            ))
            return rewritten, outcome, evidences, blocks

        elapsed = int((time.perf_counter() - t) * 1000)
        if verdict.sufficient or not verdict.rewrite.strip():
            stages.append(StageInfo(
                name="agentic_gate", elapsed_ms=elapsed,
                detail=f"证据充分，沿用原检索：{verdict.reason or '未说明原因'}",
            ))
            return rewritten, outcome, evidences, blocks

        rewrite = verdict.rewrite.strip()[:500]
        retry = await self.retrieval.retrieve(rewrite, req.paper_ids, top_k=top_k)
        merged_hits = _merge_hits(retry.hits, outcome.hits)
        evidences2 = self._build_evidences(merged_hits)
        blocks2 = [self._evidence_block(i, e) for i, e in enumerate(evidences2, start=1)]
        blocks2, _, _ = _fit_budget(blocks2, budget)

        outcome2 = RetrievalOutcome(
            hits=merged_hits,
            stages=[*outcome.stages, *retry.stages],
            query_used=outcome.query_used,
            expand_terms=[*outcome.expand_terms, *retry.expand_terms],
            expanded_query=retry.expanded_query,
            candidates=[*outcome.candidates, *retry.candidates],
            noise_filtered=outcome.noise_filtered + retry.noise_filtered,
            gate_threshold=outcome.gate_threshold or retry.gate_threshold,
            adaptive_recall=outcome.adaptive_recall or retry.adaptive_recall,
            adaptive_reason=retry.adaptive_reason or outcome.adaptive_reason,
            adaptive_gain=outcome.adaptive_gain + retry.adaptive_gain,
            feedback_terms=[*outcome.feedback_terms, *retry.feedback_terms],
        )
        stages.append(StageInfo(
            name="agentic_gate", elapsed_ms=elapsed,
            detail=(
                f"证据不足：{verdict.reason}；改写为「{rewrite}」二次检索，"
                f"合并 {len(merged_hits)} 条证据"
            ),
        ))
        stages.append(StageInfo(
            name="evidence_after_agentic", elapsed_ms=0,
            detail=f"二次检索后证据 {len(evidences2)} 条，预算内保留 {len(blocks2)} 条",
        ))
        stages.extend(retry.stages)
        return rewrite, outcome2, evidences2, blocks2

    async def _grade_evidences(
        self,
        question: str,
        evidences: list[Evidence],
        blocks: list[str],
        stages: list[StageInfo],
    ) -> tuple[list[Evidence], list[str], dict]:
        """逐条筛证据。模型/解析失败时保留原样，增强信号绝不打断回答。"""
        enabled = getattr(self.c.settings, "EVIDENCE_GRADING_ENABLED", True)
        refs: list[str] = []
        for block in blocks:
            m = REF_RE.search(block)
            if m:
                refs.append(f"E{m.group(1)}")
        if self.c.llm.is_stub or not enabled or not refs:
            stages.append(StageInfo(
                name="evidence_grading", elapsed_ms=0,
                detail=f"stub/已关闭/无证据 → 跳过（保留 {len(evidences)} 条）",
            ))
            return evidences, blocks, {"prompt_version": GRADING_PROMPT_VERSION, "skipped": True}

        t = time.perf_counter()
        try:
            msgs = build_grading_messages(question, blocks)
            result = await self.c.llm.chat(
                msgs, temperature=0.0, max_tokens=600, json_mode=True
            )
            obs.add_tokens(result.usage)
            grades = parse_grading(result.text, refs)
            self.c.devlog.record(
                "evidence_grading",
                provider=result.provider,
                model=result.model,
                messages=[m.to_log() for m in msgs],
                output=result.text,
                elapsed_ms=result.elapsed_ms,
                tags=["online", "grading", GRADING_PROMPT_VERSION],
            )
        except Exception as exc:  # noqa: BLE001 - 审查失败不能影响回答
            logger.warning("evidence_grading_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("evidence_grading_failed", fallback="keep_all_evidence",
                        error=type(exc).__name__)
            stages.append(StageInfo(
                name="evidence_grading", elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=f"分级调用失败，沿用原证据：{type(exc).__name__}",
            ))
            return evidences, blocks, {"prompt_version": GRADING_PROMPT_VERSION, "skipped": True}

        kept_refs, report = filter_irrelevant(refs, grades)
        kept_brackets = {f"[{r}]" for r in kept_refs}
        graded_brackets = {f"[{r}]" for r in refs}
        new_blocks: list[str] = []
        for block in blocks:
            m = REF_RE.search(block)
            if m and f"[E{m.group(1)}]" in kept_brackets:
                new_blocks.append(block)
        new_evidences = [
            e for e in evidences
            if e.citation_ref not in graded_brackets or e.citation_ref in kept_brackets
        ]
        stages.append(StageInfo(
            name="evidence_grading", elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=(
                f"{GRADING_PROMPT_VERSION}: 审 {len(refs)} 条 / 保留 {len(kept_refs)} 条 / "
                f"剔除 {report['dropped']} 条 / 存疑 {len(report['ambiguous'])} 条（存疑保留）"
            ),
        ))
        return new_evidences, new_blocks, report

    # ------------------------------------------------------------------ RCS 语境化摘要
    def _apply_contextual_summary(
        self,
        question: str,
        evidences: list[Evidence],
        blocks: list[str],
        stages: list[StageInfo],
    ) -> tuple[list[Evidence], list[str], dict, dict[str, list[str]]]:
        """RCS：逐块打分 → 按 cutoff 筛选 → 限最终来源数（借鉴 paper-qa 的 RCS）。

        与 paper-qa 的两处关键差异（改之前先看 pipelines/contextual_summary.py 头部）：
        1. 摘要**只做筛选与审计**，不替换进 prompt 的证据原文。原因是本项目
           `citation_check` 要求引用 snippet 逐字命中证据原文，摘要若改写过措辞，
           所有引用会一起判失效。
        2. `[E*]` 编号保持原位不重排，与 `_fit_budget` / `_grade_evidences` 的既有约定一致；
           重编号会让 trace、citations、降级回答三处一起错位。

        对应 paper-qa 的两个旋钮：候选数是检索层的 `RERANK_TOP_K`，最终来源数是
        `ANSWER_MAX_SOURCES`，中间由 `EVIDENCE_RELEVANCE_CUTOFF` 筛。
        """
        settings = self.c.settings
        enabled = getattr(settings, "CONTEXTUAL_SUMMARY_ENABLED", True)
        max_sents = getattr(settings, "CONTEXTUAL_SUMMARY_MAX_SENTENCES", 2)
        cutoff = float(getattr(settings, "EVIDENCE_RELEVANCE_CUTOFF", 1.0))
        max_sources = int(getattr(settings, "ANSWER_MAX_SOURCES", 0))

        if not enabled or not blocks or not evidences:
            stages.append(StageInfo(
                name="contextual_summary", elapsed_ms=0,
                detail="已关闭/无证据 → 跳过 RCS 语境化摘要",
            ))
            return evidences, blocks, {"version": CONTEXTUAL_SUMMARY_VERSION, "skipped": True}, {}

        t = time.perf_counter()
        summaries = summarize_blocks(question, blocks, max_sentences=max_sents)
        kept, report = select_summaries(summaries, cutoff=cutoff, max_sources=max_sources)
        # 把逐块分数与关键句一并留在报告里：评审可以照着公式手算复核，不用信黑箱
        report["scores"] = [{"ref": s.ref, "score": s.score} for s in summaries]
        report["key_sentences"] = {s.ref: list(s.key_sentences) for s in summaries if s.key_sentences}

        # 按 ref 对齐 block 与 evidence。不能按下标硬配：预算不足时 blocks 末尾会追加一条
        # `[系统提示]`（无 [E*]），分级跳过时两者的长度也可能不一致。
        block_by_ref: dict[str, str] = {}
        tail_blocks: list[str] = []
        for block in blocks:
            m = REF_RE.search(block)
            if m:
                block_by_ref[f"[E{m.group(1)}]"] = block
            else:
                tail_blocks.append(block)
        ev_by_ref = {e.citation_ref: e for e in evidences}

        new_evidences: list[Evidence] = []
        new_blocks: list[str] = []
        for pos in kept:
            ref = f"[{summaries[pos].ref}]"
            ev, block = ev_by_ref.get(ref), block_by_ref.get(ref)
            if ev is None or block is None:
                continue
            new_evidences.append(ev)
            new_blocks.append(block)

        if not new_evidences:
            # select_summaries 已守底留最高分 1 条；真出现空集就整单退回，绝不造出拒答
            stages.append(StageInfo(
                name="contextual_summary",
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail="RCS 未能与任何证据对齐 → 退回原证据集",
            ))
            return evidences, blocks, {**report, "fallback": True}, {}

        kept_refs = {f"[{summaries[p].ref}]" for p in kept}
        key_sentences = {
            ref: sents for ref, sents in report["key_sentences"].items()
            if f"[{ref}]" in kept_refs
        }
        stages.append(StageInfo(
            name="contextual_summary",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=rcs_summary(report) + "；摘要仅用于筛选审计，证据原文与编号不变",
        ))
        return new_evidences, new_blocks + tail_blocks, report, key_sentences

    # ------------------------------------------------------------------ 证据
    def _build_evidences(self, hits) -> list[Evidence]:
        # 一次性取回父块，用于向上扩展上下文
        parent_ids = [h.chunk.parent_chunk_id for h in hits if h.chunk.parent_chunk_id]
        parents = self.c.papers.get_chunks(parent_ids)

        evidences: list[Evidence] = []
        for idx, hit in enumerate(hits, start=1):
            title = self._paper_title(hit.chunk.paper_id)
            parent = parents.get(hit.chunk.parent_chunk_id)
            element = self._element_of(hit.chunk.paper_id, hit.chunk.element_id)
            ev = to_evidence(
                hit, idx, paper_title=title,
                parent_text=parent.text if parent else "", element=element,
            )
            evidences.append(ev)
        return evidences

    async def _enrich_figures(
        self, evidences: list[Evidence], question: str
    ) -> list[tuple[Evidence, float]]:
        if self.c.vlm.is_stub:
            return []
        cap = getattr(self.c.settings, "MAX_VLM_FIGURES_PER_ANSWER", 5)
        selected = _select_figures(evidences, question, cap)
        for ev, _ in selected:
            name = ev.image_url.rsplit("/", 1)[-1]
            img = asset_path(self.c, ev.paper_id, name)
            if img is None:
                continue
            try:
                msgs = build_vlm_figure_messages(question, img)
                result = await self.c.vlm.chat(msgs, temperature=0.1, max_tokens=800)
                ev.vlm_note = result.text.strip()
                self.c.devlog.record(
                    "vlm",
                    provider=result.provider,
                    model=result.model,
                    messages=[m.to_log() for m in msgs],
                    output=ev.vlm_note,
                    elapsed_ms=result.elapsed_ms,
                    paper_id=ev.paper_id,
                    tags=["online", "figure_qa", PROMPT_VERSION],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("vlm_figure_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                obs.degrade("vlm_figure_failed", fallback="figure_caption_only",
                            error=type(exc).__name__, paper_id=ev.paper_id)
        return selected

    def _tag_sources(self, evidences: list[Evidence], stages: list[StageInfo]) -> dict:
        """标注每条证据的来源（看图 / 图注 / 正文 / 表格 / 公式）。

        必须在 `_enrich_figures` 之后调用：`figure_image` 与 `figure_caption` 的唯一区别
        就是 `vlm_note` 有没有内容，早于读图算会把所有插图一律降级成「只用了图注」。
        """
        enabled = getattr(self.c.settings, "EVIDENCE_SOURCE_TAGGING_ENABLED", True)
        t = time.perf_counter()
        report = tag_evidence_sources(evidences, enabled=enabled)
        stages.append(StageInfo(
            name="source_tagging",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=source_tags_summary(report),
        ))
        return report

    def _evidence_block(self, idx: int, ev: Evidence) -> str:
        kind = {
            "text": "正文",
            "figure": "插图",
            "table": "表格",
            "formula": "公式",
        }.get(ev.element_type, "证据")
        loc = f"论文《{ev.paper_title}》第 {ev.page} 页"
        if ev.section:
            loc += f" · 章节：{ev.section}"
        if ev.figure_no:
            loc += f" · Figure {ev.figure_no}"
        if ev.element_type == "table" and ev.text:
            loc += " · 表格"

        parts = [f"[E{idx}] 来源：{loc}（{kind}）"]
        if ev.element_type == "figure":
            parts.append(f"图注/描述：{ev.text[:600]}")
            if ev.vlm_note:
                parts.append(f"【VLM 视觉解读】\n{ev.vlm_note[:1200]}")
        elif ev.element_type == "table":
            parts.append(f"表格内容摘要：{ev.text[:800]}")
            if ev.html:
                parts.append(f"<table>\n{ev.html[:MAX_TABLE_HTML]}\n</table>")
        elif ev.element_type == "formula":
            parts.append(f"LaTeX：{ev.text[:600]}")
        else:
            parts.append(f"原文：{ev.text[:1200]}")
        return "\n".join(parts)

    # ------------------------------------------------------------------ 生成后自检
    async def _check_faithfulness(
        self, req: ChatRequest, text: str, prepared: Prepared, stages: list[StageInfo]
    ) -> dict:
        """生成后忠实度自检：答案是否被证据支撑 + 是否回答了问题。

        只写 trace/stages，不改写答案；stub/关闭/失败一律返回 unknown 报告。
        """
        enabled = getattr(self.c.settings, "FAITHFULNESS_CHECK_ENABLED", True)
        if (
            not enabled
            or self.c.llm.is_stub
            or prepared.refused
            or not text.strip()
            or not prepared.blocks
        ):
            stages.append(StageInfo(
                name="faithfulness_check", elapsed_ms=0,
                detail="stub/已关闭/拒答/无证据 → 跳过忠实度自检",
            ))
            return faithfulness_report(parse_faithfulness(""))

        t = time.perf_counter()
        try:
            msgs = build_faithfulness_messages(req.question, text, prepared.blocks)
            result = await self.c.llm.chat(msgs, temperature=0.0, max_tokens=240, json_mode=True)
            obs.add_tokens(result.usage)
            verdict = parse_faithfulness(result.text)
            self.c.devlog.record(
                "faithfulness",
                provider=result.provider,
                model=result.model,
                messages=[m.to_log() for m in msgs],
                output=result.text,
                elapsed_ms=result.elapsed_ms,
                tags=["online", "faithfulness", self._faithfulness_version],
            )
            report = faithfulness_report(verdict)
        except Exception as exc:  # noqa: BLE001 - 自检失败不能影响已生成的答案
            logger.warning("faithfulness_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("faithfulness_check_failed", fallback="skip_check",
                        error=type(exc).__name__)
            report = faithfulness_report(parse_faithfulness(""))
            report["error"] = type(exc).__name__
        stages.append(StageInfo(
            name="faithfulness_check",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=(
                f"grounded={report['grounded']} / relevant={report['relevant']} / "
                f"结论={report['ok']}"
                + (f"（{report['reason']}）" if report["reason"] else "")
            ),
        ))
        return report

    _faithfulness_version = "faithfulness-v1"

    # ------------------------------------------------------------------ 逐句核查与结构化答案
    def _check_claims(
        self, text: str, prepared: Prepared, stages: list[StageInfo]
    ) -> dict:
        """逐句主张核查：把答案拆成独立主张，逐条定位证据块并标支撑档位。

        规则版（claim-lex-v1），不调用模型，stub 环境同样生效；只写报告，不改写答案。
        与 faithfulness 互补：那个判整体，这个指出具体哪一句没有出处。
        """
        enabled = getattr(self.c.settings, "CLAIM_CHECK_ENABLED", True)
        if not enabled or prepared.refused or not (text or "").strip():
            stages.append(StageInfo(
                name="claim_check", elapsed_ms=0,
                detail="已关闭/拒答/空答案 → 跳过逐句核查",
            ))
            return claims_report(check_claims("", []))

        t = time.perf_counter()
        verdict = check_claims(text, prepared.blocks)
        stages.append(StageInfo(
            name="claim_check",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=claims_summary(verdict),
        ))
        return claims_report(verdict)

    def _build_answer_fields(
        self, req: ChatRequest, text: str, prepared: Prepared, stages: list[StageInfo]
    ) -> dict:
        """结构化答案抽取：按提问类型套用固定字段，抽不到就标缺失，不猜数值。

        规则抽取（typed-answer-v1），与检索层拒答区分：那是"没证据"，这是"有证据但无字段"。
        """
        enabled = getattr(self.c.settings, "TYPED_ANSWER_ENABLED", True)
        if not enabled or prepared.refused or not (text or "").strip():
            stages.append(StageInfo(
                name="typed_answer", elapsed_ms=0,
                detail="已关闭/拒答/空答案 → 跳过结构化抽取",
            ))
            return fields_report(build_typed_answer("", "", []))

        t = time.perf_counter()
        typed = build_typed_answer(req.question, text, prepared.blocks)
        stages.append(StageInfo(
            name="typed_answer",
            elapsed_ms=int((time.perf_counter() - t) * 1000),
            detail=fields_summary(typed),
        ))
        return fields_report(typed)

    async def _reflexion_rebuild(
        self, req: ChatRequest, prepared: Prepared, missing: tuple[str, ...], top_k: int
    ) -> Prepared | None:
        """带缺失要点再检索一轮，重建证据与消息；失败返回 None，沿用原 prepared。"""
        retry_query = f"{prepared.rewritten} {' '.join(missing)}".strip()[:1000]
        try:
            outcome = await self.retrieval.retrieve(retry_query, req.paper_ids, top_k=top_k)
            evidences = self._build_evidences(outcome.hits)
            blocks = [self._evidence_block(i, e) for i, e in enumerate(evidences, start=1)]
            blocks = self._compress_context(blocks, prepared.rewritten, prepared.stages)
            blocks, _, _ = _fit_budget(
                blocks,
                adaptive_evidence_budget(
                    classify_intent(req.question), self.c.settings.EVIDENCE_TOKEN_BUDGET
                ),
            )
            # 重试路径同样过一遍 RCS，否则反思重生成会绕过 cutoff 与来源数上限，
            # 同一进程里两条链路的口径就不一致了
            evidences, blocks, rcs_report, key_sents = self._apply_contextual_summary(
                req.question, evidences, blocks, prepared.stages
            )
            prepared.rcs = rcs_report
            prepared.key_sentences = key_sents
            if not evidences:
                return None
            prepared.evidences = evidences
            # 重试没再跑 VLM 读图，所以插图会如实降级成 figure_caption；
            # 这里必须重标，否则响应里留着上一轮的 source_tags，指向已不存在的证据。
            prepared.source_tags = self._tag_sources(evidences, prepared.stages)
            prepared.blocks = blocks
            prepared.messages = build_answer_messages(
                prepared.rewritten, blocks, get_preset(req.preset).answer_addendum
                if get_preset(req.preset) else ""
            )
            prepared.trace = self._build_trace(
                req, prepared.rewritten, outcome,
                classify_intent(req.question), top_k, evidences,
                adaptive_evidence_budget(
                    classify_intent(req.question), self.c.settings.EVIDENCE_TOKEN_BUDGET
                ),
                blocks,
            )
            prepared.stages.extend(outcome.stages)
            return prepared
        except Exception as exc:  # noqa: BLE001 - 反思重试失败回退首轮
            logger.warning("reflexion_rebuild_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            obs.degrade("reflexion_rebuild_failed", fallback="keep_first_answer",
                        error=type(exc).__name__)
            return None

    async def _generate_final(
        self, req: ChatRequest, prepared: Prepared, top_k: int, *, degraded: bool = False
    ) -> tuple[str, dict, dict, Prepared]:
        """生成答案 → 答案层反思（限 1 轮）→ 忠实度自检。

        返回 (最终文本, faithfulness 报告, reflexion 报告, 最终 prepared)。
        stub/degraded 只拼装证据，不做需模型的自检（写跳过 stage）。
        """
        if prepared.refused:
            return _refusal_answer(prepared.refusal_reason), {}, {}, prepared
        if degraded:
            prepared.stages.append(StageInfo(
                name="reflexion", elapsed_ms=0, detail="stub 降级 → 跳过答案层反思",
            ))
            prepared.stages.append(StageInfo(
                name="faithfulness_check", elapsed_ms=0, detail="stub 降级 → 跳过忠实度自检",
            ))
            return _compose_degraded_answer(prepared), {}, {}, prepared

        # 主生成调用是会真正打断回答的那一步：超时 / 401 / 429 / 5xx 都在这里
        # 降级成证据摘录。这样「API key 耗尽」得到的是可验证的部分结果，而不是 500。
        try:
            result = await self.c.llm.chat(prepared.messages, temperature=0.2, max_tokens=2400)
        except Exception as exc:  # noqa: BLE001 - 上游故障不能变成整请求失败
            logger.warning("llm_generate_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
            error_name = type(exc).__name__
            obs.degrade("llm_generate_failed", fallback="evidence_excerpt", error=error_name)
            prepared.runtime_degraded = True
            prepared.runtime_degraded_reason = f"生成模型调用失败（{error_name}），返回检索证据摘录"
            prepared.stages.append(StageInfo(
                name="generate", elapsed_ms=0,
                detail=f"生成失败降级为证据摘录：{error_name}",
            ))
            prepared.stages.append(StageInfo(
                name="reflexion", elapsed_ms=0, detail="生成降级 → 跳过答案层反思",
            ))
            prepared.stages.append(StageInfo(
                name="faithfulness_check", elapsed_ms=0, detail="生成降级 → 跳过忠实度自检",
            ))
            return _compose_degraded_answer(prepared), {}, {}, prepared
        obs.add_tokens(result.usage)
        text = result.text
        self.c.devlog.record(
            "generate",
            provider=result.provider,
            model=result.model,
            messages=[m.to_log() for m in prepared.messages],
            output=text,
            elapsed_ms=result.elapsed_ms,
            paper_id=req.paper_ids[0] if req.paper_ids else "",
            tags=["online", "qa", PROMPT_VERSION],
        )

        reflex_report: dict = {}
        enabled = getattr(self.c.settings, "REFLEXION_ENABLED", True)
        if enabled and not self.c.llm.is_stub and prepared.blocks:
            t = time.perf_counter()
            try:
                msgs = build_reflexion_messages(req.question, text, prepared.blocks)
                r = await self.c.llm.chat(msgs, temperature=0.0, max_tokens=240, json_mode=True)
                obs.add_tokens(r.usage)
                verdict = parse_reflexion(r.text)
                self.c.devlog.record(
                    "reflexion",
                    provider=r.provider,
                    model=r.model,
                    messages=[m.to_log() for m in msgs],
                    output=r.text,
                    elapsed_ms=r.elapsed_ms,
                    tags=["online", "reflexion", "reflexion-v1"],
                )
                retried = False
                if verdict.should_retry:
                    rebuilt = await self._reflexion_rebuild(req, prepared, verdict.missing, top_k)
                    if rebuilt is not None:
                        retry_result = await self.c.llm.chat(
                            rebuilt.messages, temperature=0.2, max_tokens=2400
                        )
                        obs.add_tokens(retry_result.usage)
                        text = retry_result.text
                        self.c.devlog.record(
                            "generate",
                            provider=retry_result.provider,
                            model=retry_result.model,
                            messages=[m.to_log() for m in rebuilt.messages],
                            output=text,
                            elapsed_ms=retry_result.elapsed_ms,
                            paper_id=req.paper_ids[0] if req.paper_ids else "",
                            tags=["online", "qa", "reflexion-retry", PROMPT_VERSION],
                        )
                        prepared = rebuilt
                        retried = True
                reflex_report = reflexion_report(verdict, retried=retried)
                prepared.stages.append(StageInfo(
                    name="reflexion",
                    elapsed_ms=int((time.perf_counter() - t) * 1000),
                    detail=(
                        f"充分={verdict.sufficient}"
                        + (f"；缺失 {len(verdict.missing)} 项：{'、'.join(verdict.missing)}" if verdict.missing else "")
                        + ("；已带反馈二次检索重生成" if retried else "；未触发重试")
                    ),
                ))
            except Exception as exc:  # noqa: BLE001 - 反思失败沿用首轮答案
                logger.warning("reflexion_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                obs.degrade("reflexion_failed", fallback="keep_first_answer",
                            error=type(exc).__name__)
                reflex_report = {"prompt_version": "reflexion-v1", "error": type(exc).__name__}
                prepared.stages.append(StageInfo(
                    name="reflexion", elapsed_ms=0,
                    detail=f"反思失败，沿用首轮答案：{type(exc).__name__}",
                ))
        else:
            prepared.stages.append(StageInfo(
                name="reflexion", elapsed_ms=0, detail="stub/已关闭/无证据 → 跳过答案层反思",
            ))

        faith_report = await self._check_faithfulness(req, text, prepared, prepared.stages)
        return text, faith_report, reflex_report, prepared

    # ------------------------------------------------------------------ 可观测性
    def _observe_generation(
        self,
        req: ChatRequest,
        prepared: Prepared,
        *,
        citations: list[Citation],
        degraded: bool,
        elapsed_ms: int,
        stream: bool = False,
    ) -> None:
        """一次回答一条 generation 事件：token 用量、证据预算占用、降级与拒答都在这里。"""
        settings = self.c.settings
        budget = int(getattr(settings, "EVIDENCE_TOKEN_BUDGET", 0) or 0)
        evidence_tokens = int(getattr(prepared.trace, "evidence_tokens", 0) or 0)
        utilization = (evidence_tokens / budget) if budget > 0 else 0.0
        reason = (
            prepared.runtime_degraded_reason
            or ("未配置 LLM_API_KEY" if self.c.llm.is_stub else "")
        )
        obs.emit(
            "generation",
            question=req.question[:200],
            preset=req.preset,
            stream=stream,
            degraded=bool(degraded),
            degraded_reason=reason[:300],
            refused=bool(prepared.refused),
            evidence_count=len(prepared.evidences),
            citations=len(citations),
            evidence_tokens=evidence_tokens,
            token_budget=budget,
            token_utilization=round(utilization, 4),
            elapsed_ms=elapsed_ms,
            **obs.current_tokens(),
        )
        obs.alert("token_utilization", utilization, stage="generation")

    # ------------------------------------------------------------------ 回答
    async def answer(self, req: ChatRequest) -> ChatResponse:
        started = time.perf_counter()
        prepared = await self._prepare(req)
        t = time.perf_counter()
        degraded = self.c.llm.is_stub

        if prepared.direct_answer:
            # 免检索：确定性回复，不调用任何模型、不做引用校验
            prepared.stages.append(StageInfo(
                name="generate", elapsed_ms=0, detail="免检索确定性回复（未调用生成模型）",
            ))
            return ChatResponse(
                session_id=req.session_id,
                question=req.question,
                answer=prepared.direct_answer,
                stages=prepared.stages,
                degraded=False,
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )

        intent = classify_intent(req.question)
        top_k = adaptive_top_k(intent, self.c.settings.RERANK_TOP_K)

        # 生成 →（非 stub）答案层反思 1 轮 → 忠实度自检；拒答/stub 在内部安全跳过
        text, faith_report, reflex_report, prepared = await self._generate_final(
            req, prepared, top_k, degraded=degraded
        )
        if prepared.runtime_degraded:
            degraded = True  # 真实上游故障：响应必须如实标注，不能假装模型生成
        elif self.c.llm.is_stub:
            obs.degrade("llm_stub", fallback="evidence_excerpt",
                        reason_text="未配置 LLM_API_KEY")
        generate_detail = (
            "refused（未调用生成模型）" if prepared.refused
            else ("生成失败→证据摘录" if prepared.runtime_degraded
                  else ("stub" if degraded else self.c.llm.model))
        )
        prepared.stages.append(
            StageInfo(
                name="generate",
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=generate_detail,
            )
        )
        citations = [] if prepared.refused else self._citations(prepared.evidences, text)
        citations, citation_check = validate_citations(citations, prepared.evidences)
        prepared.stages.append(
            StageInfo(
                name="citation_check", elapsed_ms=0,
                detail=f"逐字校验 {citation_check.checked} 条，保留 {citation_check.kept} 条，丢弃 {len(citation_check.dropped)} 条",
            )
        )
        claims_result = self._check_claims(text, prepared, prepared.stages)
        fields_result = self._build_answer_fields(req, text, prepared, prepared.stages)
        # 胶囊放在最后：它要固化的是「最终被逐字校验保留下来」的那批引用
        capsule = self._build_capsule(req.question, text, prepared, citations)
        total_ms = int((time.perf_counter() - started) * 1000)
        self._observe_generation(
            req, prepared, citations=citations, degraded=degraded, elapsed_ms=total_ms
        )
        return ChatResponse(
            session_id=req.session_id,
            question=req.question,
            answer=text,
            rewritten_query=prepared.rewritten,
            citations=citations,
            evidences=prepared.evidences,
            stages=prepared.stages,
            trace=prepared.trace,
            conflicts=prepared.conflicts,
            degraded=degraded,
            degraded_reason=(
                prepared.runtime_degraded_reason
                if prepared.runtime_degraded
                else ("未配置 LLM_API_KEY，回答由检索证据直接拼装，非大模型生成" if degraded else "")
            ),
            refused=prepared.refused,
            refusal_reason=prepared.refusal_reason,
            grading=prepared.grading,
            rcs=prepared.rcs,
            source_tags=prepared.source_tags,
            profile=profile_report(self.c.settings),
            config_fingerprint=self.config_fingerprint,
            evidence_capsule=capsule,
            citation_check=citation_check.model_dump(),
            faithfulness=faith_report,
            reflexion=reflex_report,
            claims=claims_result,
            answer_fields=fields_result,
            elapsed_ms=total_ms,
        )

    # ------------------------------------------------------------------ 流式
    async def stream_answer(self, req: ChatRequest):
        started = time.perf_counter()
        prepared = await self._prepare(req)
        degraded = self.c.llm.is_stub
        if degraded:
            obs.degrade("llm_stub", fallback="evidence_excerpt",
                        reason_text="未配置 LLM_API_KEY", stream=True)
        if prepared.direct_answer:
            # 免检索：逐字吐出确定性回复后直接 done，不调用模型
            for piece in _iter_text(prepared.direct_answer):
                yield {"type": "delta", "text": piece}
            prepared.stages.append(StageInfo(
                name="generate", elapsed_ms=0, detail="免检索确定性回复（未调用生成模型）",
            ))
            yield {
                "type": "done",
                "citations": [],
                "stages": [s.model_dump() for s in prepared.stages],
                "citation_check": {},
                "faithfulness": {},
                "reflexion": {},
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }
            return

        yield {
            "type": "meta",
            "rewritten": prepared.rewritten,
            "stages": [s.model_dump() for s in prepared.stages],
            "evidences": [e.model_dump() for e in prepared.evidences],
            "trace": prepared.trace.model_dump() if prepared.trace else None,
            "conflicts": prepared.conflicts,
            "degraded": degraded,
            "degraded_reason": "未配置 LLM_API_KEY，回答由检索证据直接拼装" if degraded else "",
            "refused": prepared.refused,
            "refusal_reason": prepared.refusal_reason,
            "grading": prepared.grading,
            "rcs": prepared.rcs,
            "source_tags": prepared.source_tags,
            "profile": profile_report(self.c.settings),
            "config_fingerprint": self.config_fingerprint,
        }

        t = time.perf_counter()
        if prepared.refused:
            collected = _refusal_answer(prepared.refusal_reason)
            for piece in _iter_text(collected):
                yield {"type": "delta", "text": piece}
        elif degraded:
            for piece in _iter_text(_compose_degraded_answer(prepared)):
                yield {"type": "delta", "text": piece}
            collected = _compose_degraded_answer(prepared)
        else:
            pieces: list[str] = []
            try:
                async for delta in self.c.llm.stream(prepared.messages, temperature=0.2, max_tokens=2400):
                    pieces.append(delta)
                    yield {"type": "delta", "text": delta}
                collected = "".join(pieces)
            except Exception as exc:  # noqa: BLE001 - 流式中断用证据摘录补齐
                error_name = type(exc).__name__
                logger.warning("llm_stream_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                obs.degrade("llm_stream_failed", fallback="evidence_excerpt", error=error_name)
                prepared.runtime_degraded = True
                prepared.runtime_degraded_reason = (
                    f"流式生成中断（{error_name}），已输出片段后附检索证据摘录"
                )
                collected = "".join(pieces)
                for piece in _iter_text(_compose_degraded_answer(prepared)):
                    yield {"type": "delta", "text": piece}
                collected += "\n" + _compose_degraded_answer(prepared)
            self.c.devlog.record(
                "generate",
                provider=self.c.llm.name,
                model=self.c.llm.model,
                messages=[m.to_log() for m in prepared.messages],
                output=collected,
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                paper_id=req.paper_ids[0] if req.paper_ids else "",
                tags=["online", "qa", "stream", PROMPT_VERSION],
            )

        degraded = degraded or prepared.runtime_degraded
        generate_detail = (
            "refused（未调用生成模型）" if prepared.refused
            else ("生成中断→证据摘录" if prepared.runtime_degraded
                  else ("stub" if degraded else self.c.llm.model))
        )
        prepared.stages.append(
            StageInfo(
                name="generate",
                elapsed_ms=int((time.perf_counter() - t) * 1000),
                detail=generate_detail,
            )
        )
        raw_citations = [] if prepared.refused else self._citations(prepared.evidences, collected)
        citations, citation_check = validate_citations(raw_citations, prepared.evidences)
        prepared.stages.append(
            StageInfo(
                name="citation_check", elapsed_ms=0,
                detail=f"逐字校验 {citation_check.checked} 条，保留 {citation_check.kept} 条，丢弃 {len(citation_check.dropped)} 条",
            )
        )

        # 流式已在逐字输出，无法对"重生成版"再流一次：这里只做判定并写进 done 帧，
        # 不触发二次检索重生成（那会让用户看到两段答案）。需要带反馈重试请用非流式 /chat。
        reflex_report: dict = {}
        if not degraded and not prepared.refused and not self.c.llm.is_stub and prepared.blocks:
            if getattr(self.c.settings, "REFLEXION_ENABLED", True):
                try:
                    msgs = build_reflexion_messages(req.question, collected, prepared.blocks)
                    r = await self.c.llm.chat(msgs, temperature=0.0, max_tokens=240, json_mode=True)
                    obs.add_tokens(r.usage)
                    verdict = parse_reflexion(r.text)
                    reflex_report = reflexion_report(verdict, retried=False)
                    prepared.stages.append(StageInfo(
                        name="reflexion", elapsed_ms=r.elapsed_ms,
                        detail=(
                            f"流式仅判定不重生成：充分={verdict.sufficient}"
                            + (f"；缺失 {'、'.join(verdict.missing)}" if verdict.missing else "")
                        ),
                    ))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("reflexion_stream_failed", extra={"extra_fields": {"err": str(exc)[:200]}})
                    obs.degrade("reflexion_failed", fallback="skip_check",
                                error=type(exc).__name__)
                    reflex_report = {"prompt_version": "reflexion-v1", "error": type(exc).__name__}
        faith_report = await self._check_faithfulness(req, collected, prepared, prepared.stages)
        claims_result = self._check_claims(collected, prepared, prepared.stages)
        fields_result = self._build_answer_fields(req, collected, prepared, prepared.stages)
        capsule = self._build_capsule(req.question, collected, prepared, citations)
        total_ms = int((time.perf_counter() - started) * 1000)
        self._observe_generation(
            req, prepared, citations=citations, degraded=degraded,
            elapsed_ms=total_ms, stream=True,
        )
        yield {
            "type": "done",
            "degraded": degraded,
            "degraded_reason": (
                prepared.runtime_degraded_reason
                if prepared.runtime_degraded
                else ("未配置 LLM_API_KEY，回答由检索证据直接拼装" if degraded else "")
            ),
            "citations": [c.model_dump() for c in citations],
            "stages": [s.model_dump() for s in prepared.stages],
            "citation_check": citation_check.model_dump(),
            "faithfulness": faith_report,
            "reflexion": reflex_report,
            "claims": claims_result,
            "answer_fields": fields_result,
            "evidence_capsule": capsule,
            "config_fingerprint": self.config_fingerprint,
            "elapsed_ms": total_ms,
        }

    # ------------------------------------------------------------------ 辅助
    def _build_capsule(
        self, question: str, answer: str, prepared: Prepared, citations: list[Citation]
    ) -> dict:
        """把本次回答的证据固化成可审计胶囊（借鉴 ragvia 的 evidence capsule）。

        这里不只是「打包」：落盘后**读回再校验一遍**，把 `self_check` 一并返回。
        等于每次回答都自带一份「我落盘的证据没被写坏」的证明——这正是胶囊的意义：
        证据要能走出本进程，先得证明它在现场是完好的。
        """
        enabled = getattr(self.c.settings, "EVIDENCE_CAPSULE_ENABLED", True)
        if not enabled:
            return {"schema": CAPSULE_SCHEMA, "enabled": False}
        trace = prepared.trace
        retrieval = {
            "intent": getattr(trace, "intent", "") if trace else "",
            "top_k": getattr(trace, "top_k", 0) if trace else 0,
            "evidence_budget": getattr(trace, "evidence_budget", 0) if trace else 0,
        }
        capsule = build_capsule(
            question=question,
            citations=citations,
            config_fingerprint=self.config_fingerprint,
            retrieval=retrieval,
            answer=answer,
        )

        stored, fresh = "", False
        root = getattr(self.c.settings, "DATA_DIR", None)
        persist = getattr(self.c.settings, "EVIDENCE_CAPSULE_PERSIST", True) and root is not None
        if persist:
            try:
                path = capsule_path(capsule["capsule_id"], root)
                # id 由内容派生：同问 + 同配置 + 同证据不会重复写盘
                fresh = not path.exists()
                if fresh:
                    path = save_capsule(capsule, root)
                stored = str(path)
                self_check = verify_capsule(load_capsule(capsule["capsule_id"], root) or {})
            except Exception as exc:  # noqa: BLE001 - 落盘失败不能影响已经生成的答案
                logger.warning(
                    "capsule_persist_failed", extra={"extra_fields": {"err": str(exc)[:200]}}
                )
                obs.degrade("capsule_persist_failed", fallback="in_memory_only",
                            error=type(exc).__name__)
                self_check = {"ok": False, "error": type(exc).__name__}
        else:
            self_check = verify_capsule(capsule)

        prepared.stages.append(StageInfo(
            name="evidence_capsule",
            elapsed_ms=0,
            detail=capsule_summary(capsule, self_check) + ("；已落盘" if stored else "；未落盘"),
        ))
        return {
            "schema": CAPSULE_SCHEMA,
            "enabled": True,
            "capsule_id": capsule["capsule_id"],
            "capsule_hash": capsule["capsule_hash"],
            "config_hash": self.config_fingerprint.get("hash", ""),
            "counts": capsule["counts"],
            "stored": stored,
            "fresh": fresh,
            "self_check": self_check,
        }

    def _citations(self, evidences: list[Evidence], answer: str) -> list[Citation]:
        return parse_citations(evidences, answer)

    def _paper_title(self, paper_id: str) -> str:
        paper = self.c.papers.get(paper_id)
        return paper.title if paper else paper_id

    def _element_of(self, paper_id: str, element_id: str) -> Element | None:
        if not element_id:
            return None
        cache = self._element_cache.get(paper_id)
        if cache is None:
            cache = {e.element_id: e for e in self.c.papers.list_elements(paper_id, limit=2000)}
            self._element_cache[paper_id] = cache
        return cache.get(element_id)


def parse_citations(evidences: list[Evidence], answer: str) -> list[Citation]:
    """从答案中解析 [E*] 引用，映射回证据实体。

    纯函数：按首次出现顺序去重；答案无引用时退化为全部证据
    （前端至少能看到证据清单）；引用了不存在的编号则忽略——防幻觉引用。
    """
    refs: list[str] = []
    for m in REF_RE.finditer(answer or ""):
        r = f"[E{m.group(1)}]"
        if r not in refs:
            refs.append(r)
    if not refs:
        refs = [e.citation_ref for e in evidences]

    by_ref = {e.citation_ref: e for e in evidences}
    out: list[Citation] = []
    for ref in refs:
        ev = by_ref.get(ref)
        if ev is None:
            continue
        out.append(
            Citation(
                ref=ref,
                paper_id=ev.paper_id,
                paper_title=ev.paper_title,
                page=ev.page,
                section=ev.section,
                element_type=ev.element_type,
                figure_no=ev.figure_no,
                element_id="",
                snippet=ev.text[:260],
                image_url=ev.image_url,
                source_kind=ev.source_kind,
                used_images=ev.used_images,
            )
        )
    return out


def _compress_block(block: str, keep: int = 160) -> str:
    """低相关证据的压缩版：保留来源定位行，正文截断为摘要片段。

    编号 [E*] 在首行原样保留，引用映射不受影响；被压缩不等于被丢弃，
    模型仍知道这条证据存在，只是内容被截短。
    """
    lines = block.split("\n")
    head = lines[0]
    body = "\n".join(lines[1:]).strip()
    if len(body) <= keep:
        return block
    return f"{head}\n{body[:keep]}…（以下内容因长度限制省略，仅保留摘要）"


def _fit_budget(blocks: list[str], budget: int) -> tuple[list[str], int, int]:
    """两级 token 预算策略：整块保留 → 压缩摘要 → 丢弃。

    证据块已按相关性从高到低排列，因此：
    1. 头部证据尽量整块保留（模型需要完整上下文才能准确引用）；
    2. 放不下的尾部证据先降级为「来源行 + 摘要片段」，让模型知道证据
       存在、可引用，只是内容被截短——宁给线索，不留黑洞；
    3. 压缩后仍放不下的才真正丢弃，并在末尾追加系统提示说明缺口。
    编号保持原位不重排，保证 [E*] 引用与前端证据列表一一对应；
    至少保留第一条，避免空证据导致模型无锚点可依。
    """
    if budget <= 0:
        return blocks, 0, 0
    kept: list[str] = []
    used = 0
    omitted = 0
    compressed = 0
    for block in blocks:
        cost = estimate_tokens(block)
        if kept and used + cost > budget:
            short = _compress_block(block)
            short_cost = estimate_tokens(short)
            if short_cost < cost and used + short_cost <= budget:
                kept.append(short)
                used += short_cost
                compressed += 1
                continue
            omitted += 1
            continue
        kept.append(block)
        used += cost
    if omitted or compressed:
        notes = []
        if compressed:
            notes.append(f"{compressed} 条相关证据因上下文长度限制仅保留摘要")
        if omitted:
            notes.append(f"{omitted} 条未完整给出")
        kept.append(
            f"[系统提示] 另有 {'；'.join(notes)}；"
            "如当前证据不足以回答问题，请明确说明，不要推测未给出的内容。"
        )
    return kept, omitted, compressed


def _evidence_detail(
    evidences: list[Evidence], blocks: list[str], omitted: int, compressed: int = 0
) -> str:
    used = sum(estimate_tokens(b) for b in blocks)
    detail = f"{len(evidences)} 条证据 / 约 {used} tokens"
    if compressed:
        detail += f" / {compressed} 条压缩"
    if omitted:
        detail += f" / 省略 {omitted} 条"
    return detail


def _evidence_line(ev) -> str:
    """单条证据在降级回答里的呈现。

    公式必须包 `$$…$$`：前端 KaTeX 只认定界符里的 LaTeX，裸文本会被当普通字符串原样吐出。
    曾经漏掉这一步——页面上"公式已渲染"是假的，实际一条都没渲染。
    这里优先用 `latex` 字段（解析器规整过的），没有才退回 `text`。
    """
    if ev.element_type == "formula" or ev.latex:
        body = (ev.latex or ev.text or "").strip()
        if body:
            return f"$${body}$$"
    return (ev.text or "")[:200]


def _compose_degraded_answer(prepared: Prepared) -> str:
    """无模型时的降级回答：把命中的证据原文摘出来，让链路可验证但不假装懂。"""
    lines = [
        "> 当前未配置 LLM_API_KEY，以下为**检索证据原文摘录**，用于验证召回链路，非大模型生成。",
        "",
        "## 命中证据",
    ]
    for i, ev in enumerate(prepared.evidences, start=1):
        loc = f"《{ev.paper_title}》第 {ev.page} 页"
        if ev.figure_no:
            loc += f" · Figure {ev.figure_no}"
        # 用证据自带的 citation_ref，不能按列表位置重新数：分级 / RCS / 预算裁剪后
        # 编号会有空洞（E1、E3、E5），重新编号会让这里的 [E*] 与 citation_check、
        # 前端证据列表对不上，parse_citations 还会把对不上的引用直接丢掉。
        ref = ev.citation_ref or f"[E{i}]"
        lines.append(f"- {ref} {loc}｜{_evidence_line(ev)}")
    lines += [
        "",
        "## 推断（非原文）",
        "（降级模式下不提供推断）",
        "",
        "## 证据不足说明",
        "配置 LLM_API_KEY 后，本处将输出基于上述证据的模型回答。",
    ]
    return "\n".join(lines)


def _refusal_answer(reason: str) -> str:
    """确定性拒答文案：明确说没有证据，不编造、不调用模型。"""
    head = "证据不足，无法给出有出处的回答。"
    detail = f"（{reason}）" if reason else ""
    return (
        f"{head}{detail}\n\n"
        "请换一种问法，或用 -p / 论文库指定具体论文后重试。"
        "本项目不会在没有证据时编造答案。"
    )


def _iter_text(text: str, size: int = 24):
    for i in range(0, len(text), size):
        yield text[i : i + size]


__all__ = ["GenerationService"]
