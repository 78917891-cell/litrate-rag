"""项目文档一致性扫描单测（期望值手工核算，不引用被测模块的内部正则）。"""

from app.pipelines.doc_consistency import (
    DEFAULT_TERM_GROUPS,
    DOC_CONSISTENCY_VERSION,
    check_length_units,
    check_numeric_precision,
    check_term_groups,
    run_consistency_checks,
    visible_lines,
)


def test_version_is_stable():
    assert DOC_CONSISTENCY_VERSION == "doc-consistency-lex-v1"


def test_default_term_groups_cover_self_reference_and_sd():
    assert set(DEFAULT_TERM_GROUPS) == {"self-reference", "standard-deviation"}
    assert "this study" in DEFAULT_TERM_GROUPS["self-reference"]
    assert "SD" in DEFAULT_TERM_GROUPS["standard-deviation"]


def test_term_variants_in_two_sources_flagged():
    sources = {
        "a.md": "This study uses GraphNet.\n",
        "b.md": "This work also uses Graph Net.\n",
    }
    groups = {"method": ("GraphNet", "Graph Net")}
    findings = check_term_groups(sources, groups)
    assert len(findings) == 1
    assert findings[0].code == "term_variants_present"
    assert "GraphNet=1" in findings[0].message
    assert "Graph Net=1" in findings[0].message
    assert any("GraphNet" in e for e in findings[0].evidence)
    assert any("Graph Net" in e for e in findings[0].evidence)


def test_term_single_variant_clean():
    sources = {"a.md": "GraphNet is used here.\nGraphNet again.\n"}
    assert check_term_groups(sources, {"method": ("GraphNet", "Graph Net")}) == []


def test_term_in_code_fence_is_ignored():
    sources = {
        "a.md": "GraphNet is our method.\n```\nGraph Net appears only in a snippet\n```\n",
    }
    assert check_term_groups(sources, {"method": ("GraphNet", "Graph Net")}) == []


def test_visible_lines_skips_fences_and_tex_comments():
    text = "line1 % comment\n```python\nhidden\n```\nline2 50\\% kept\n"
    lines = list(visible_lines(text))
    assert lines == [(1, "line1 "), (5, "line2 50\\% kept")]


def test_numeric_precision_variant_flagged():
    sources = {"doc.md": "Recall 0.7750 in Table 2.\nRecall is 0.775 in text.\n"}
    findings = check_numeric_precision(sources)
    assert len(findings) == 1
    assert findings[0].code == "numeric_precision_variant"
    assert "0.775" in findings[0].message
    assert "4 位小数=1" in findings[0].message
    assert "3 位小数=1" in findings[0].message


def test_numeric_integer_and_decimal_same_value_flagged():
    sources = {"doc.md": "We ran 32 configurations.\nThe rate is 32.0 percent.\n"}
    findings = check_numeric_precision(sources)
    assert len(findings) == 1
    assert findings[0].code == "numeric_precision_variant"


def test_numeric_same_precision_and_version_numbers_clean():
    sources = {"doc.md": "Recall 0.775 and precision 0.880; prompt v1.3.1.\n"}
    assert check_numeric_precision(sources) == []


def test_length_units_same_quantity_flagged():
    sources = {
        "a.md": "The cover is 35 mm thick.\n",
        "b.md": "The cover thickness is 3.5 cm.\n",
    }
    findings = check_length_units(sources)
    assert len(findings) == 1
    assert findings[0].code == "equivalent_length_unit_variant"
    assert "0.035 m" in findings[0].message
    assert "mm=1" in findings[0].message
    assert "cm=1" in findings[0].message


def test_length_units_different_quantities_clean():
    # 35 mm = 3.5 cm；这里第二段用 4.5 cm（= 45 mm），确实不是同一个长度
    sources = {"a.md": "Cover 35 mm; gap 4.5 cm.\n"}
    assert check_length_units(sources) == []


def test_length_units_ignore_millimolar_case():
    # mM（毫摩尔）不是长度单位，不能被读成 mm
    sources = {"a.md": "Concentration 5 mM.\nLength 5 mm.\n"}
    assert check_length_units(sources) == []


def test_run_checks_uses_default_groups_when_none():
    sources = {
        "a.md": "This study reports standard deviation.\n",
        "b.md": "This work reports SD.\n",
    }
    findings = run_consistency_checks(sources)
    codes = [f.code for f in findings]
    assert "term_variants_present" in codes
    # 两组默认术语组都命中：self-reference 与 standard-deviation
    messages = " ".join(f.message for f in findings)
    assert "self-reference" in messages
    assert "standard-deviation" in messages


def test_run_checks_empty_term_groups_allowed():
    sources = {"a.md": "This study vs this work with 0.775 vs 0.7750.\n"}
    findings = run_consistency_checks(sources, term_groups={})
    assert [f.code for f in findings] == ["numeric_precision_variant"]


def test_parse_term_group_requires_name_and_two_variants():
    from app.pipelines.doc_consistency import parse_term_group

    assert parse_term_group("method=GraphNet|Graph Net") == ("method", ("GraphNet", "Graph Net"))
    for bad in ("method=GraphNet", "=A|B", "no_separator"):
        try:
            parse_term_group(bad)
        except ValueError:
            continue
        raise AssertionError(f"应拒绝非法术语组：{bad}")


def test_consistency_sweep_cli_exit_code_and_json(tmp_path, capsys):
    from types import SimpleNamespace

    from app.cli_research import cmd_consistency_sweep

    doc = tmp_path / "a.md"
    args = SimpleNamespace(
        paths=[str(doc)], term_group=[], no_default_term_groups=False,
        json=True, out="", fail_on_findings=False,
    )
    doc.write_text("This study reports 0.775.\n", encoding="utf-8")
    assert cmd_consistency_sweep(args) == 0

    doc.write_text("This study reports 0.775.\nThis work reports 0.7750.\n", encoding="utf-8")
    args.fail_on_findings = True
    assert cmd_consistency_sweep(args) == 1
    printed = capsys.readouterr().out
    assert "term_variants_present" in printed
    assert "numeric_precision_variant" in printed
