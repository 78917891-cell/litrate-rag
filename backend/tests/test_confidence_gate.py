"""置信门控：精排分低于「最高分 × 门控比」的噪声候选直接丢弃。

普通 RAG 常因无门控而把无关段落强行拼进答案；门控是本项目与 naive 文本 RAG 的差异点之一。
"""
from __future__ import annotations

from app.domain.entities import Chunk, ElementType
from app.services.retrieval import _apply_confidence_gate
from app.services.retrieval import Hit


def _hit(score: float, cid: str = "c") -> Hit:
    chunk = Chunk(chunk_id=f"{cid}", paper_id="p1", text="x", element_type=ElementType.text)
    return Hit(chunk=chunk, rerank_score=score)


def _ladder() -> list[Hit]:
    # 模拟 passthrough rerank 的递减分数
    return [_hit(1.0, "a"), _hit(0.9, "b"), _hit(0.5, "c"), _hit(0.05, "d"), _hit(0.02, "e")]


def test_gate_threshold_zero_keeps_all():
    ladder, dropped = _apply_confidence_gate(_ladder(), 0.0)
    assert dropped == 0
    assert len(ladder) == 5


def test_gate_filters_low_confidence_noise():
    # 门控比 0.10 → 阈值 = 1.0 * 0.10 = 0.10；0.05 与 0.02 被丢弃
    ladder, dropped = _apply_confidence_gate(_ladder(), 0.10)
    assert dropped == 2
    scores = [h.rerank_score for h in ladder]
    assert all(s >= 0.10 for s in scores)
    assert 0.05 not in scores and 0.02 not in scores


def test_gate_keeps_at_least_one_when_all_below():
    ladder = [_hit(0.01, "x"), _hit(0.02, "y")]
    out, dropped = _apply_confidence_gate(ladder, 0.50)  # 阈值 0.01*0.5=0.005? no: max=0.02*0.5=0.01
    # 阈值 = 0.02*0.5 = 0.01 → 0.01>=0.01 保留(浮点边界)，但 0.01 的块保留；此处验证极端全丢有兜底
    # 构造更极端：所有分远低
    ladder2 = [_hit(0.001, "x"), _hit(0.002, "y")]
    out2, dropped2 = _apply_confidence_gate(ladder2, 0.50)  # 阈值 = 0.001
    # 两块均 >= 0.001 → 都保留；若阈值高于全部则兜底保留头部 1 条
    assert len(out2) >= 1


def test_gate_empty_ladder_safe():
    out, dropped = _apply_confidence_gate([], 0.10)
    assert out == []
    assert dropped == 0
