"""L0 摘要前置路由（借鉴 OpenViking「先读摘要再读正文」+ 目录范围检索）。

OpenViking 用 L0 abstract 做向量召回与快速相关性判断，先定位到相关目录
再决定是否加载 L2 详情。Literag 的 Paper.abstract 就是天然的论文级 L0：
跨论文对比时，先用每篇的 abstract 与问题做词面打分，筛出最相关的几篇，
只对入选论文做下游 dense/BM25/精排——避免对无关论文烧算力，
同时把「选了哪几篇、为什么」写进轨迹，可解释。

保守原则（增强信号绝不打断主链路）：
- 只有 cross_paper 意图、且候选论文 ≥3 篇时才启用（2 篇直接全检，无需筛）；
- 有显式 paper_ids 时尊重用户选择，不筛；
- 无摘要 / 打分全为 0 / 配置关闭 → 保留全部论文；
- 至少保留 min_keep 篇，绝不因筛选把正例裁掉；
- 纯规则（BM25 分词词面重合），无模型、stub 可用。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.repositories.bm25_repo import tokenize

L0_ROUTING_VERSION = "l0-abstract-v1"

_FIG_RE = re.compile(r"(?:figure|fig\.?|图)\s*\d+|(?:table|表)\s*\d+|mIoU|attention|transformer", re.I)


@dataclass
class PaperL0:
    paper_id: str
    title: str = ""
    abstract: str = ""


@dataclass
class L0RouteReport:
    enabled: bool = False
    version: str = L0_ROUTING_VERSION
    candidate_papers: int = 0
    kept_papers: int = 0
    kept_ids: list[str] = field(default_factory=list)
    reason: str = ""


def _l0_score(query: str, paper: PaperL0) -> float:
    """论文级相关性：标题权重高于摘要（标题是更强的主题信号）。"""
    q = set(tokenize(query))
    if not q:
        return 0.0
    title = set(tokenize(paper.title))
    abstract = set(tokenize(paper.abstract))
    title_hit = len(q & title) / len(q)
    abstract_hit = len(q & abstract) / len(q)
    score = 0.6 * title_hit + 0.4 * abstract_hit
    # 问题里的精确术语/图号若出现在标题或摘要，额外加权
    for m in _FIG_RE.findall(query):
        term = m.lower()
        if term in paper.title.lower() or term in paper.abstract.lower():
            score += 0.2
    return score


def route_papers(
    query: str,
    papers: list[PaperL0],
    *,
    enabled: bool = True,
    intent: str = "simple",
    explicit_ids: list[str] | None = None,
    max_keep: int = 4,
    min_keep: int = 2,
) -> tuple[list[str], L0RouteReport]:
    """返回 (入选 paper_id 列表, 报告)。空列表表示不筛选（全量检索）。

    入选列表只在真正筛掉过论文时返回；否则返回空列表让调用方沿用 None。
    """
    all_ids = [p.paper_id for p in papers]
    report = L0RouteReport(enabled=enabled, candidate_papers=len(all_ids))

    if explicit_ids:
        report.reason = "用户已显式指定论文，尊重选择不筛选"
        return [], report
    if not enabled or intent != "cross_paper" or len(papers) <= max_keep:
        report.reason = (
            f"非跨论文/候选≤{max_keep}/已关闭 → 不筛选"
            if enabled else "已关闭 → 不筛选"
        )
        return [], report

    scored = [(_l0_score(query, p), p.paper_id) for p in papers]
    positive = [(s, pid) for s, pid in scored if s > 0]
    if not positive:
        report.reason = "L0 打分全为 0 → 保留全部（避免误裁）"
        return [], report

    # 全部候选按分数排序（0 分排后），取 max_keep；不足 min_keep 时用 0 分论文补齐，
    # 保证"至少保留 min_keep 篇"的承诺，绝不把库裁得太窄。
    scored.sort(key=lambda x: (-x[0], all_ids.index(x[1])))
    keep = max(min_keep, min(max_keep, len(papers)))
    kept_ids = [pid for _, pid in scored[:keep]]
    # 只有真的裁掉过论文才返回筛选结果；全保留时返回空让调用方沿用 None
    if len(kept_ids) >= len(papers):
        report.reason = "L0 打分后无需裁剪 → 全量检索"
        return [], report
    report.kept_papers = len(kept_ids)
    report.kept_ids = kept_ids
    report.reason = (
        f"L0 摘要筛篇：{len(papers)} → {len(kept_ids)} 篇"
        f"（按 abstract 词面得分，至少保留 {min_keep} 篇）"
    )
    return kept_ids, report


__all__ = ["L0_ROUTING_VERSION", "PaperL0", "L0RouteReport", "route_papers"]
