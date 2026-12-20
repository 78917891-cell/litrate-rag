"""证据边界审查单测（期望值手工核算，不引用被测模块常量）。"""

from app.pipelines.evidence_boundary import (
    EVIDENCE_BOUNDARY_VERSION,
    review_boundary,
    check_dimension_signals,
    check_modality,
    check_number_agreement,
)


def test_version_is_stable():
    # 版本字符串手工写死，防止无意改名破坏 trace 契约
    assert EVIDENCE_BOUNDARY_VERSION == "evidence-boundary-lex-v1"


def test_number_agreement_passes_when_value_present():
    findings = check_number_agreement(
        "The method achieves 17.5 points on Benchmark-X.",
        "We report 17.5 points on Benchmark-X in Table 2.",
    )
    assert findings == []


def test_number_agreement_flags_missing_number():
    # 结论写 17.5，证据只给了 15.2 → 必须报弱结论
    findings = check_number_agreement(
        "It reaches 17.5 points.",
        "It reaches 15.2 points on the held-out set.",
    )
    assert len(findings) == 1
    assert findings[0].dimension == "number_agreement"
    assert findings[0].severity == "weakens_conclusion"
    assert "17.5" in findings[0].detail


def test_modality_catches_may_to_does_escalation():
    # 证据 may，结论 does → 改变结论级
    findings = check_modality(
        "The method does improve accuracy.",
        "This may improve accuracy in our setting.",
    )
    assert len(findings) == 1
    assert findings[0].dimension == "modality"
    assert findings[0].severity == "changes_conclusion"


def test_modality_chinese_hedge():
    findings = check_modality(
        "该方法必然提升精度。",
        "该方法可能提升精度。",
    )
    assert any(f.dimension == "modality" and f.severity == "changes_conclusion" for f in findings)


def test_modality_clean_when_hedge_preserved():
    findings = check_modality(
        "The method may improve accuracy.",
        "This may improve accuracy in our setting.",
    )
    assert findings == []


def test_dimension_signals_reported_vs_not():
    text = (
        "We use the same training data and budget as the baseline. "
        "No data leakage was observed; we use a group split. "
        "GPU memory and latency are reported."
    )
    status = check_dimension_signals(text)
    # 三项显式提到，选择压力未提
    assert status["baseline_alignment"] == "reported"
    assert status["leakage"] == "reported"
    assert status["cost_scope"] == "reported"
    assert status["selection_pressure"] == "not_reported"


def test_full_reports_not_reported_dimensions():
    # 证据干净但不交代 baseline/选择压力/泄漏/成本，四项都该报 not_reported
    report = review_boundary(
        "The method works.",
        "The method uses a transformer encoder and reports 90% accuracy.",
    )
    status = report.dimension_status
    assert sorted(k for k, v in status.items() if v == "not_reported") == [
        "baseline_alignment", "cost_scope", "leakage", "selection_pressure",
    ]
    # 选择压力/泄漏缺失是最高级
    assert report.overall_severity == "changes_conclusion"


def test_full_report_clean_when_all_dimensions_covered():
    report = review_boundary(
        "The method may work with 90% accuracy.",
        (
            "We use the same training data and budget as the baseline. "
            "No data leakage; group split was applied. "
            "GPU memory and latency are reported. "
            "This may work with 90% accuracy under the same setting. "
            "We did not tune on the test set."
        ),
    )
    # handling: check_dimension_signals 里 selection_pressure 含 "test set"，"did not tune on the test set" 会命中
    assert report.dimension_status["selection_pressure"] == "reported"
    assert report.overall_severity == "none"


def test_report_to_dict_shape():
    report = review_boundary("It reaches 17.5 points.", "It reaches 15.2 points.")
    d = report.to_dict()
    assert d["version"] == "evidence-boundary-lex-v1"
    assert isinstance(d["findings"], list)
    assert "number_agreement" in d["dimension_status"] or d["findings"]
    # 数字漂移是 weakens，但证据没交代选择压力/泄漏（changes），取最高级 → changes
    assert d["overall_severity"] == "changes_conclusion"
