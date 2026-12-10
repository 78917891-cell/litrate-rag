"""RAG_Techniques 借鉴项的契约测试。

覆盖：
1. 索引侧章节上下文（见 test_chunking.py）
2. 相关性 + 多样性排序（MMR 轻量版）
3. 低置信自适应补召回触发条件
4. 反馈闭环：近期相似差评的可复用检索词

期望值手工核算，不引用被测模块的常量。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.domain.entities import Chunk, ElementType, Hit
from app.pipelines.feedback_signals import collect_feedback_terms
from app.services.retrieval import _mmr_rerank, _needs_adaptive_recall


# ------------------------------------------------------------------ 2. MMR
def _chunk(cid: str, text: str) -> Chunk:
    return Chunk(chunk_id=cid, paper_id="p1", text=text, element_type=ElementType.text)


def test_mmr_suppresses_near_duplicate_in_favor_of_diverse_chunk():
    # a 与 a_dup 词面完全相同，b 分数略低于 a_dup 但内容互补。
    fused = [("a", 0.90), ("a_dup", 0.60), ("b", 0.58)]
    chunk_map = {
        "a": _chunk("a", "adapter segmentation transformer mIoU"),
        "a_dup": _chunk("a_dup", "adapter segmentation transformer mIoU"),
        "b": _chunk("b", "loss objective lambda"),
    }
    out = _mmr_rerank(fused, chunk_map, lamb=0.72, max_items=2)
    assert [cid for cid, _ in out] == ["a", "b"]


def test_mmr_lambda_one_keeps_pure_relevance_order():
    fused = [("a", 0.90), ("a_dup", 0.60), ("b", 0.58)]
    chunk_map = {cid: _chunk(cid, "unique text " + cid) for cid, _ in fused}
    out = _mmr_rerank(fused, chunk_map, lamb=1.0, max_items=3)
    assert [cid for cid, _ in out] == ["a", "a_dup", "b"]


def test_mmr_skips_missing_chunks_without_crash():
    fused = [("ghost", 0.9), ("a", 0.5)]
    out = _mmr_rerank(fused, {"a": _chunk("a", "text")}, max_items=2)
    assert [cid for cid, _ in out] == ["a"]


# ------------------------------------------------------------------ 3. 自适应补召回
def _hit(score: float) -> Hit:
    hit = Hit(chunk=_chunk("c1", "text"))
    hit.rerank_score = score
    return hit


def test_adaptive_recall_triggers_when_gate_leaves_no_evidence():
    needs, reason = _needs_adaptive_recall([], k=6, min_evidence=2, score_threshold=0.20)
    assert needs is True
    assert "无可用证据" in reason


def test_adaptive_recall_triggers_when_too_few_evidences():
    needs, reason = _needs_adaptive_recall([_hit(0.95)], k=6, min_evidence=2, score_threshold=0.20)
    assert needs is True
    assert "少于 2 条" in reason


def test_adaptive_recall_triggers_when_top_score_is_low():
    needs, reason = _needs_adaptive_recall(
        [_hit(0.10), _hit(0.08)], k=6, min_evidence=2, score_threshold=0.20
    )
    assert needs is True
    assert "低于低置信阈值" in reason


def test_adaptive_recall_not_triggered_for_confident_results():
    needs, reason = _needs_adaptive_recall(
        [_hit(0.91), _hit(0.84)], k=6, min_evidence=2, score_threshold=0.20
    )
    assert needs is False
    assert reason == ""


# ------------------------------------------------------------------ 4. 反馈闭环
class _FeedbackRepo:
    def __init__(self, rows: list[dict] | None = None, *, raises: bool = False) -> None:
        self.rows = rows or []
        self.raises = raises

    def list_recent(self, limit: int = 100, rating: str = "") -> list[dict]:
        if self.raises:
            raise RuntimeError("db unavailable")
        return self.rows[:limit]


def _row(when: datetime, *, question: str, comment: str, error_type: str = "", fid: str = "x") -> dict:
    return {
        "feedback_id": fid,
        "question": question,
        "comment": comment,
        "error_type": error_type,
        "created_at": when.isoformat(),
    }


def test_single_bad_case_does_not_pollute_query():
    now = datetime.now(timezone.utc)
    repo = _FeedbackRepo([
        _row(now, question="Figure 3 说明了什么", comment="mIoU 数值说错了", error_type="metric", fid="one"),
    ])
    terms, meta = collect_feedback_terms(repo, "Figure 3 说明了什么", now=now)
    assert terms == []
    assert meta["scanned"] == 1
    assert meta["similar"] == 1


def test_two_similar_bad_cases_reuse_terms():
    now = datetime.now(timezone.utc)
    rows = [
        _row(now, question="Figure 3 说明了什么", comment="mIoU 数值说错了", error_type="metric", fid="a"),
        _row(now, question="Figure 3 的指标是什么", comment="mIoU 指标不对", error_type="metric", fid="b"),
    ]
    terms, meta = collect_feedback_terms(_FeedbackRepo(rows), "Figure 3 说明了什么", now=now)
    assert "miou" in terms
    assert "metric" in terms
    assert meta["support"]["miou"] == 2
    assert "figure" not in terms  # 查询里已有的词不重复追加


def test_unrelated_bad_case_is_ignored():
    now = datetime.now(timezone.utc)
    rows = [
        _row(now, question="训练策略是什么", comment="mIoU 数值说错了", fid="a"),
        _row(now, question="训练策略怎么调", comment="mIoU 指标不对", fid="b"),
    ]
    terms, meta = collect_feedback_terms(_FeedbackRepo(rows), "Figure 3 说明了什么", now=now)
    assert terms == []
    assert meta["similar"] == 0


def test_old_feedback_expires():
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=60)
    rows = [
        _row(old, question="Figure 3 说明了什么", comment="mIoU 数值说错了", fid="a"),
        _row(old, question="Figure 3 的指标是什么", comment="mIoU 指标不对", fid="b"),
    ]
    terms, meta = collect_feedback_terms(_FeedbackRepo(rows), "Figure 3 说明了什么", now=now)
    assert terms == []
    assert meta["scanned"] == 0


def test_feedback_repo_exception_degrades_to_no_signal():
    terms, meta = collect_feedback_terms(
        _FeedbackRepo(raises=True), "Figure 3 说明了什么"
    )
    assert terms == []
    assert meta["scanned"] == 0
