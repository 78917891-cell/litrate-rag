"""文献六维评分单测（期望值手工核算，不引用被测模块常量）。"""

from app.pipelines.paper_scoring import (
    PAPER_SCORING_VERSION,
    WEIGHTS,
    PaperSignals,
    rank_papers,
    score_paper,
)


def test_version_and_weights():
    assert PAPER_SCORING_VERSION == "paper-scoring-lex-v1"
    # 权重手工核算：35+20+15+10+10+10=100
    assert WEIGHTS == {"topic": 35, "method": 20, "journal": 15,
                       "network": 10, "applied": 10, "archival": 10}
    assert sum(WEIGHTS.values()) == 100


def test_full_signals_score_100():
    s = PaperSignals(
        paper_id="p1", title="Full",
        topic_keyword_hits=5,              # 5*7=35 封顶
        has_experiment_design=True,        # 12
        has_analysis_method=True,          # 8 → 20
        venue_tier="top",                  # 15
        tracked_author_hit=True,           # 6
        tracked_institution_hit=True,      # 4 → 10
        has_protocol=True, has_dataset=True, has_benchmark=True,   # 12 封顶 10
        is_survey=True, is_foundational=True, is_teaching=True,   # 12 封顶 10
    )
    r = score_paper(s)
    assert r.total == 100
    assert r.gate == "pass"
    assert r.scores["topic"] == 35


def test_topic_gate_rejects_low_topic_even_if_top_venue():
    # 主题词 0 → 主题分 0 <10，一票否决；哪怕顶刊+全方法分
    s = PaperSignals(
        paper_id="p2", title="Irrelevant top paper",
        topic_keyword_hits=0,
        has_experiment_design=True, has_analysis_method=True,
        venue_tier="top",
        has_protocol=True, has_dataset=True, has_benchmark=True,
    )
    r = score_paper(s)
    assert r.scores["topic"] == 0
    assert r.gate == "rejected"
    # 重算总分：0+20+15+0+10+0=45
    assert r.total == 45


def test_total_is_recomputed_not_trusted():
    # dataclass 不接受外部 total 字段，这里验证 total 恒等于六维之和
    s = PaperSignals(paper_id="p3", topic_keyword_hits=2,
                     venue_tier="normal")  # 14 + 0 + 7 = 21
    r = score_paper(s)
    assert r.total == sum(r.scores.values())
    assert r.total == 21
    assert r.gate == "pass"  # 14 >= 10


def test_caps_never_exceed_weights():
    s = PaperSignals(
        paper_id="p4", topic_keyword_hits=99,          # 693 → 钳到 35
        has_protocol=True, has_dataset=True, has_benchmark=True,  # 12 → 钳到 10
        is_survey=True, is_foundational=True, is_teaching=True,  # 12 → 钳到 10
    )
    r = score_paper(s)
    for k, w in WEIGHTS.items():
        assert r.scores[k] <= w
    assert r.total == 55  # 35+0+0+0+10+10


def test_rank_papers_puts_rejected_last():
    relevant = PaperSignals(paper_id="rel", topic_keyword_hits=3)  # 21 pass
    irrelevant_top = PaperSignals(paper_id="top", topic_keyword_hits=1,
                                  venue_tier="top", has_experiment_design=True)  # 7+20+15=42 rejected
    ranked = rank_papers([irrelevant_top, relevant])
    # 一票否决的排末尾，哪怕它总分 42 > 21
    assert [p.paper_id for p in ranked] == ["rel", "top"]
    assert ranked[0].gate == "pass"
    assert ranked[1].gate == "rejected"


def test_to_dict_shape():
    r = score_paper(PaperSignals(paper_id="x", topic_keyword_hits=2))
    d = r.to_dict()
    assert d["version"] == "paper-scoring-lex-v1"
    assert set(d["scores"]) == {"topic", "method", "journal", "network", "applied", "archival"}
    assert d["total"] == 14
