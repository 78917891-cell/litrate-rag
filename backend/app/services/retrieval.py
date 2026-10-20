"""在线检索：稠密向量 + BM25 双路召回 → RRF 融合 → CrossEncoder 精排。"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

from app.domain.entities import Chunk, Element, ElementType, Hit
from app.pipelines.lexicon import expand_query
from app.services.container import Container
from app.schemas.chat import Evidence, StageInfo

RERANK_CANDIDATES = 40


@dataclass
class RetrievalOutcome:
    hits: list[Hit]
    stages: list[StageInfo]
    query_used: str
    expand_terms: list[str] = field(default_factory=list)
    expanded_query: str = ""
    # 精排后的完整候选阶梯（含未入选的尾部），供检索轨迹面板展示"为什么是这几条"
    candidates: list[Hit] = field(default_factory=list)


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
            docs = [self._doc_of(h) for h in candidates]
            ranked = await self.c.reranker.rerank(expanded, docs, len(candidates))
            ladder = [candidates[i] for i, _ in ranked]
            for score, hit in zip([s for _, s in ranked], ladder):
                hit.rerank_score = score
            hits = ladder[:k]
        else:
            hits = []
        stages.append(StageInfo(name="rerank", elapsed_ms=int((time.perf_counter() - t) * 1000),
                                detail=f"{self.c.reranker.name} → {len(hits)} evidences"))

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
        )

    @staticmethod
    def _doc_of(hit: Hit) -> str:
        prefix = f"[{hit.chunk.element_type.value}] "
        return f"{prefix}{hit.chunk.text[:1200]}"


def _rrf(dense: list[tuple[str, float]], sparse: list[tuple[str, float]], k: int = 60):
    scores: dict[str, float] = {}
    for rank, (cid, _) in enumerate(dense, start=1):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    for rank, (cid, _) in enumerate(sparse, start=1):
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
