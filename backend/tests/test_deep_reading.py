"""深读协议输出契约单测（期望值手工核算，不引用被测模块常量）。"""

from app.pipelines.deep_reading import (
    DEEP_READING_VERSION,
    build_deep_reading_report,
    judge_load_bearing,
)


def test_version():
    assert DEEP_READING_VERSION == "deep-reading-lex-v1"


def test_load_bearing_requires_ablation():
    v = judge_load_bearing("cross-attention", "We run an ablation removing cross-attention and it collapses.")
    assert v.verdict == "load_bearing"
    assert "cross-attention" == v.component


def test_load_bearing_decoration_when_no_effect():
    v = judge_load_bearing("color jitter", "Removing color jitter has no effect on the result.")
    assert v.verdict == "decoration"


def test_load_bearing_contributing_with_controlled_comparison():
    v = judge_load_bearing("pretraining", "We compare against a version without pretraining.")
    assert v.verdict == "contributing"


def test_load_bearing_not_established_without_control():
    # 来源协议：没做隔离对照就是 not established，不因篇幅大就认承重
    v = judge_load_bearing("big backbone", "We emphasize the big backbone throughout the paper.")
    assert v.verdict == "not_established"
    assert v.evidence == ""


def test_ablation_on_one_component_does_not_promote_another():
    # 回归测试：正文只对 cross-attention 做了消融，不能把 backbone 也判成承重
    body = "We run an ablation removing cross-attention and it collapses."
    assert judge_load_bearing("cross-attention", body).verdict == "load_bearing"
    assert judge_load_bearing("backbone", body).verdict == "not_established"


def test_reconstruction_checklist_has_six_items():
    r = build_deep_reading_report("A paper about transformers.")
    assert len(r.reconstruction) == 6
    names = [c.name for c in r.reconstruction]
    assert names == [
        "prior_state_and_break",
        "headline_claim",
        "what_was_given_up",
        "forced_choices",
        "falsification_test",
        "hyperparameter_artifact",
    ]


def test_reconstruction_status_from_signals():
    body = (
        "Existing approaches struggle with this task. We propose a new method. "
        "This comes at the cost of extra compute. To test whether it works, we run an ablation."
    )
    r = build_deep_reading_report(body)
    statuses = {c.name: c.status for c in r.reconstruction}
    assert statuses["prior_state_and_break"] == "reported"
    assert statuses["headline_claim"] == "reported"
    assert statuses["what_was_given_up"] == "reported"
    assert statuses["falsification_test"] == "reported"
    assert statuses["forced_choices"] == "not_reported"
    assert statuses["hyperparameter_artifact"] == "not_reported"


def test_formula_checks():
    body = "where x denotes the input, measured in ms. For example, substituting x=2 gives 4."
    r = build_deep_reading_report(body)
    checks = {c.name: c.status for c in r.formula_checks}
    assert checks["symbol_definition"] == "reported"
    assert checks["unit_or_meaning"] == "reported"
    assert checks["worked_micro_example"] == "reported"


def test_formula_checks_missing_micro_example():
    r = build_deep_reading_report("where x denotes the input.")
    checks = {c.name: c.status for c in r.formula_checks}
    assert checks["symbol_definition"] == "reported"
    assert checks["worked_micro_example"] == "not_reported"


def test_deliverable_slots_are_names_not_text():
    r = build_deep_reading_report("any", components=["module A"])
    # 六个槽位名，不含自由文本句子（不以句号结尾，长度短）
    assert len(r.deliverable_slots) == 6
    assert all(len(s) < 70 and not s.endswith("。") for s in r.deliverable_slots)
    assert r.load_bearing[0].component == "module A"
    assert r.load_bearing[0].verdict == "not_established"


def test_to_dict_shape():
    r = build_deep_reading_report("We propose X.", components=["X"])
    d = r.to_dict()
    assert d["version"] == "deep-reading-lex-v1"
    assert len(d["reconstruction"]) == 6
    assert len(d["load_bearing"]) == 1
    assert len(d["formula_checks"]) == 3
    assert isinstance(d["deliverable_slots"], list)
