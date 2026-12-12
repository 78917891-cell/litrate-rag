"""轻量 MaxSim 近似分与融合：机制形状可测，且明确不是 ColBERT。"""
from __future__ import annotations

from app.pipelines.maxsim import MAXSIM_VERSION, blend_scores, maxsim_score


def test_exact_and_near_terms_score_high():
    query = "mIoU Swin-B Figure 3 的消融结果"
    related = "方法使用 Swin-B 作为骨干，mIoU 达到 45.2，Figure 3 给出消融结果。"
    unrelated = "本项目采用随机森林处理表格数据，准确率在测试集上达到 0.91。"
    assert maxsim_score(query, related) > 0.6
    assert maxsim_score(query, unrelated) < 0.2
    assert MAXSIM_VERSION.startswith("maxsim-")


def test_maxsim_is_normalized_and_symmetric_brush():
    score = maxsim_score("attention attention attention", "attention")
    assert 0.0 <= score <= 1.0
    # 查询词去重后只有一个词，不应因为重复三次而放大
    assert score == maxsim_score("attention", "attention")


def test_blend_weight_zero_preserves_original_scores():
    original = [-1.0, 0.4, 2.3]
    assert blend_scores(original, [0.9, 0.1, 0.5], 0.0) == original


def test_blend_uses_normalized_rerank_and_bounded_maxsim():
    blended = blend_scores([1.0, 3.0], [1.0, 0.0], 0.5)
    assert blended[0] == 0.5
    assert blended[1] == 0.5
    assert all(0.0 <= x <= 1.0 for x in blend_scores([-5.0, 9.0], [0.2, 0.8], 0.3))
