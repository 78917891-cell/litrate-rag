"""查询规划：意图识别 / 子查询分解 / 自适应 topK 与证据预算。"""
from __future__ import annotations

from app.pipelines.query_plan import (
    adaptive_evidence_budget,
    adaptive_top_k,
    classify_intent,
    plan_sub_queries,
)


class TestClassifyIntent:
    def test_simple_single_paper(self):
        assert classify_intent("Figure 3 说明了什么结论？") == "simple"
        assert classify_intent("损失函数怎么定义的") == "complex"

    def test_cross_paper_keywords(self):
        assert classify_intent("这两篇论文的方法有什么区别？") == "cross_paper"
        assert classify_intent("compare A and B on COCO") == "cross_paper"
        assert classify_intent("哪个方法更优") == "cross_paper"

    def test_complex_keywords(self):
        assert classify_intent("为什么要引入注意力机制") == "complex"
        assert classify_intent("消融实验去掉了哪些模块") == "complex"
        assert classify_intent("全面总结这篇论文") == "complex"

    def test_cross_beats_complex(self):
        # 同时含"为什么"和"对比"时，跨论文优先（影响召回策略最关键）
        assert classify_intent("为什么这两篇论文的对比结果不同") == "cross_paper"

    def test_empty_question_is_simple(self):
        assert classify_intent("") == "simple"


class TestSubQueries:
    def test_cross_paper_splits_by_title(self):
        subs = plan_sub_queries("两者在数据集上表现如何？", ["Paper A", "Paper B"])
        assert len(subs) == 2
        assert "Paper A" in subs[0] and "Paper B" in subs[1]

    def test_simple_question_no_split(self):
        assert plan_sub_queries("Figure 3 讲了什么", ["A", "B"]) == []

    def test_single_paper_no_split(self):
        assert plan_sub_queries("两者区别", ["Only One"]) == []

    def test_blank_titles_filtered(self):
        subs = plan_sub_queries("对比一下", ["A", "", "  ", "B"])
        assert subs == ["对比一下（针对论文《A》）", "对比一下（针对论文《B》）"]


class TestAdaptive:
    def test_top_k_monotonic_by_intent(self):
        base = 6
        simple = adaptive_top_k("simple", base)
        complex_ = adaptive_top_k("complex", base)
        cross = adaptive_top_k("cross_paper", base)
        assert simple < complex_ < cross
        assert simple >= 3

    def test_top_k_never_below_floor(self):
        assert adaptive_top_k("simple", base=3) >= 3

    def test_budget_ordered(self):
        assert (
            adaptive_evidence_budget("simple")
            < adaptive_evidence_budget("complex")
            < adaptive_evidence_budget("cross_paper")
        )
