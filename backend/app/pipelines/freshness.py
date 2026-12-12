"""数据新鲜度追踪（借鉴 OpenViking 的 freshness / pending_child_changes）。

与 `index_manifest.py` 互补，两者职责不同：
- index_manifest 管**配置漂移**：检索参数换了但索引还在按旧口径解释；
- 本模块管**数据陈旧**：论文正文/分块变了但派生索引（向量、元素增强）没同步。

OpenViking 用 `pending_child_changes` 统计"已变但没反映到父摘要的直接子项"，
达到阈值才刷新父级。Literag 的等价物是：论文的 `content_hash` / `n_chunk`
与当前实际分块数、向量库点数是否一致——不一致说明这篇论文的派生索引陈旧，
应提示重建而不是静默给出可能过期的证据。

设计约束：
- **纯计算 + 只读**：本模块不删数据、不改索引，只产出可被 CLI / health 展示的报告；
- 只告警不修数据，与项目一贯的"配置漂移只告警"口径一致；
- 纯规则、无模型、无网络，stub 降级可用。
"""
from __future__ import annotations

from dataclasses import dataclass, field

FRESHNESS_VERSION = 1

# 向量库点数与分块数允许的差异比例：小差异（如正在入库）不告警
_STALE_RATIO_THRESHOLD = 0.10


@dataclass
class PaperFreshness:
    paper_id: str
    title: str = ""
    status: str = "fresh"  # fresh / stale / pending / missing_hash
    recorded_hash: str = ""
    recorded_chunks: int = 0
    actual_chunks: int = 0
    vector_points: int = 0
    pending_changes: int = 0
    reason: str = ""


@dataclass
class FreshnessReport:
    version: int = FRESHNESS_VERSION
    total_papers: int = 0
    fresh: int = 0
    stale: int = 0
    pending: int = 0
    papers: list[PaperFreshness] = field(default_factory=list)

    @property
    def overall(self) -> str:
        if self.stale:
            return "stale"
        if self.pending:
            return "pending"
        return "fresh"


def evaluate_paper(
    *,
    paper_id: str,
    title: str = "",
    content_hash: str = "",
    recorded_chunks: int = 0,
    actual_chunks: int = 0,
    vector_points: int = 0,
    status: str = "ready",
) -> PaperFreshness:
    """评估单篇论文的数据新鲜度；纯函数，不访问任何 IO。"""
    pf = PaperFreshness(
        paper_id=paper_id,
        title=title,
        recorded_hash=content_hash,
        recorded_chunks=recorded_chunks,
        actual_chunks=actual_chunks,
        vector_points=vector_points,
    )
    if status != "ready":
        pf.status = "pending"
        pf.reason = f"论文状态 {status}，尚未完成入库"
        return pf
    if not content_hash:
        pf.status = "missing_hash"
        pf.pending_changes = max(0, actual_chunks - recorded_chunks)
        pf.reason = "缺少内容哈希，无法比对正文是否变化"
        return pf

    # 分块数变化 = 派生索引待刷新的直接证据（OpenViking pending_child_changes 的形状）
    delta = abs(actual_chunks - recorded_chunks)
    ratio = delta / max(1, recorded_chunks)
    if delta > 0 and ratio >= _STALE_RATIO_THRESHOLD:
        pf.status = "stale"
        pf.pending_changes = delta
        pf.reason = (
            f"分块数从 {recorded_chunks} 变为 {actual_chunks}（Δ{delta}, {ratio:.0%}），"
            "向量/元素索引可能陈旧，建议 reindex"
        )
        return pf
    # vector_points=0 表示调用方没有提供分论文向量计数（不可用），此时不据此判陈旧；
    # 只有显式给出 >0 的点数且小于记录分块数，才算"向量落后"。
    vector_behind = vector_points > 0 and recorded_chunks > 0 and vector_points < recorded_chunks
    if delta > 0 or vector_behind:
        pf.status = "pending"
        pf.pending_changes = delta
        pf.reason = (
            f"分块数差 {delta} 或向量点数 {vector_points} < 记录分块 {recorded_chunks}，"
            "轻微待刷新"
        )
        return pf
    pf.reason = "内容哈希齐全，分块与向量数一致"
    return pf


def aggregate(items: list[PaperFreshness]) -> FreshnessReport:
    report = FreshnessReport(total_papers=len(items), papers=items)
    for p in items:
        if p.status == "stale":
            report.stale += 1
        elif p.status in ("pending", "missing_hash"):
            report.pending += 1
        else:
            report.fresh += 1
    return report


def to_dict(report: FreshnessReport) -> dict:
    return {
        "version": report.version,
        "overall": report.overall,
        "total_papers": report.total_papers,
        "fresh": report.fresh,
        "stale": report.stale,
        "pending": report.pending,
        "papers": [
            {
                "paper_id": p.paper_id,
                "title": p.title,
                "status": p.status,
                "recorded_hash": p.recorded_hash[:12],
                "recorded_chunks": p.recorded_chunks,
                "actual_chunks": p.actual_chunks,
                "vector_points": p.vector_points,
                "pending_changes": p.pending_changes,
                "reason": p.reason,
            }
            for p in report.papers
        ],
    }


__all__ = [
    "FRESHNESS_VERSION",
    "PaperFreshness",
    "FreshnessReport",
    "evaluate_paper",
    "aggregate",
    "to_dict",
]
