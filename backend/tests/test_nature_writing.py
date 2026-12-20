"""Nature 写作规范检查器单测（期望值手工核算，不引用被测模块常量）。"""

from app.pipelines.nature_writing import (
    NATURE_WRITING_VERSION,
    check_evidence_chain,
    check_hedge_alignment,
    check_numeric_precision,
    check_overclaim,
    review_writing,
)


def test_version_is_stable():
    assert NATURE_WRITING_VERSION == "nature-writing-lex-v1"


def test_overclaim_flags_novelty_words():
    findings = check_overclaim("This is the first ever method; it is unprecedented and revolutionary.")
    tokens = " ".join(f.detail for f in findings)
    assert "first ever" in tokens
    assert "unprecedented" in tokens
    assert "revolutionary" in tokens
    assert all(f.code == "overclaim_lexicon" for f in findings)
    assert all(f.severity == "warning" for f in findings)


def test_overclaim_flags_chinese_absolute_words():
    findings = check_overclaim("该方法是前所未有的，必然解决所有场景。")
    detail = " ".join(f.detail for f in findings)
    assert "前所未有" in detail
    assert "必然" in detail
    assert "所有场景" in detail


def test_overclaim_clean_text_returns_empty():
    findings = check_overclaim("Our method may improve accuracy in this setting.")
    assert findings == []


def test_hedge_alignment_catches_may_to_does():
    findings = check_hedge_alignment(
        "The method does improve accuracy.",
        "This may improve accuracy in our setting.",
    )
    assert len(findings) == 1
    assert findings[0].code == "hedge_misaligned"


def test_hedge_alignment_clean_when_hedge_preserved():
    findings = check_hedge_alignment(
        "The method may improve accuracy.",
        "This may improve accuracy in our setting.",
    )
    assert findings == []


def test_evidence_chain_all_present():
    text = (
        "缺口：该方法尚未解决长文本问题。做法：我们提出一种新方法。"
        "发现：结果显示精度提升。边界：局限是仅在英文数据上适用。"
        "意义：这项工作有助于后续研究。"
    )
    status = check_evidence_chain(text)
    assert status == {"gap": "present", "design": "present", "discovery": "present",
                      "boundary": "present", "payoff": "present"}


def test_evidence_chain_reports_missing_roles():
    status = check_evidence_chain("我们发现了一个方法。")
    # 只有"发现"相关词，其他环节缺失
    assert status["discovery"] == "present"
    assert status["gap"] == "missing"
    assert status["boundary"] == "missing"


def test_numeric_precision_variant_flagged():
    findings = check_numeric_precision("Recall is 0.775. In Table 2 it is reported as 0.7750.")
    assert len(findings) == 1
    assert findings[0].code == "numeric_precision_variant"


def test_numeric_precision_same_precision_clean():
    assert check_numeric_precision("Recall 0.775 and precision 0.880.") == []


def test_review_writing_combines_checks():
    report = review_writing(
        "This is the first ever method. The method does improve accuracy.",
        evidence="This may improve accuracy.",
    )
    codes = [f.code for f in report.findings]
    assert "overclaim_lexicon" in codes
    assert "hedge_misaligned" in codes
    # 未开 require_chain，不报证据链缺失
    assert "evidence_chain_missing" not in codes


def test_review_writing_require_chain_adds_missing():
    report = review_writing("This is unprecedented.", require_chain=True)
    codes = [f.code for f in report.findings]
    assert "evidence_chain_missing" in codes
    d = report.to_dict()
    assert d["version"] == "nature-writing-lex-v1"
    assert set(d["chain_status"]) == {"gap", "design", "discovery", "boundary", "payoff"}


def test_writing_review_cli_reports_findings(tmp_path, capsys):
    from types import SimpleNamespace

    from app.cli_research import cmd_writing_review

    text = tmp_path / "answer.md"
    text.write_text(
        "This is the first ever method. The method does improve accuracy.\n",
        encoding="utf-8",
    )
    evidence = tmp_path / "evidence.txt"
    evidence.write_text("This may improve accuracy.\n", encoding="utf-8")
    args = SimpleNamespace(text=str(text), evidence=str(evidence),
                           require_chain=False, out="")
    assert cmd_writing_review(args) == 0
    printed = capsys.readouterr().out
    assert "overclaim_lexicon" in printed
    assert "hedge_misaligned" in printed
