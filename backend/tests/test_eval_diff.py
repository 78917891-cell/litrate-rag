"""eval-diff 报告对比工具测试。

验证它只做「对比」，不依赖向量库/模型；同时覆盖 k 不一致、题集变化、
阈值过滤和 CI 用的退步退出码。
"""
from __future__ import annotations

import pytest

from scripts.eval_diff import (
    build_diff_report,
    compare_reports,
    parse_eval_report,
    run,
)

QUESTION_HEADER = [
    "题号", "题型", "Naive R", "改进 R", "Naive nDCG", "改进 nDCG",
    "忠实度", "切题率", "引用准确", "数值保真", "证据数",
]


def _report_text(top_k: int, overall_rows, question_rows, fingerprint: str | None = None) -> str:
    lines = [
        "# Literag 评测报告（Naive RAG vs 改进版）",
        "",
        f"- 检索深度：k={top_k}",
    ]
    if fingerprint is not None:
        lines.append(f"- 检索配置指纹：literag.retrieval_config.v1 {fingerprint}（profile=默认；43 项参数）")
    lines += [
        "",
        "## 1. 总体对比",
        "",
        "| 指标 | Naive RAG | 改进版 | 变化 |",
        "| --- | --- | --- | --- |",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in overall_rows]
    lines += [
        "",
        "## 3. 逐题明细",
        "",
        "| " + " | ".join(QUESTION_HEADER) + " |",
        "| " + " | ".join(["---"] * len(QUESTION_HEADER)) + " |",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in question_rows]
    return "\n".join(lines) + "\n"


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_report_flattens_sides_and_normalizes_k(tmp_path):
    path = _write(
        tmp_path / "old.md",
        _report_text(
            6,
            [
                ("Recall@6", "0.800", "0.900", "+12.5%"),
                ("Faithfulness（句子级支撑率）", "—", "0.700", "—"),
            ],
            [
                ("G1", "general", "1.00", "1.00", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4"),
            ],
        ),
    )

    report = parse_eval_report(path)

    assert report.top_k == 6
    assert report.overall[("naive", "Recall@k")] == 0.8
    assert report.overall[("improved", "Recall@k")] == 0.9
    assert report.overall[("improved", "Faithfulness（句子级支撑率）")] == 0.7
    assert report.questions["G1"].category == "general"
    assert report.questions["G1"].metrics["answer_relevancy"] == 0.8
    assert report.questions["G1"].metrics["n_evidence"] == 4.0


def test_compare_detects_improvement_regression_new_and_removed(tmp_path):
    old = _write(
        tmp_path / "old.md",
        _report_text(
            6,
            [
                ("Recall@6", "0.800", "0.900", "+12.5%"),
                ("nDCG@6", "0.600", "0.700", "+16.7%"),
            ],
            [
                ("G1", "general", "1.00", "1.00", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4"),
                ("X1", "cross_paper", "0.50", "0.80", "0.30", "0.50", "0.70", "0.80", "0.90", "0.95", "8"),
            ],
        ),
    )
    new = _write(
        tmp_path / "new.md",
        _report_text(
            6,
            [
                ("Recall@6", "0.800", "0.950", "+18.8%"),
                ("nDCG@6", "0.600", "0.650", "+8.3%"),  # 总体仍上升，但改进版单项下降
                ("Faithfulness（句子级支撑率）", "—", "0.750", "—"),
            ],
            [
                ("G1", "general", "1.00", "0.80", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4"),
                ("M1", "formula", "0.00", "1.00", "0.00", "1.00", "0.75", "0.85", "1.00", "0.90", "4"),
            ],
        ),
    )

    comparison = compare_reports(parse_eval_report(old), parse_eval_report(new), threshold=0.01)

    kinds = {(c.scope, c.label): c.kind(0.01) for c in comparison.overall}
    assert kinds[("overall", "improved.Recall@k")] == "improve"
    assert kinds[("overall", "improved.nDCG@k")] == "regress"
    assert kinds[("overall", "improved.Faithfulness（句子级支撑率）")] == "new"

    question_kinds = {(c.scope, c.label): c.kind(0.01) for c in comparison.questions}
    assert question_kinds[("G1", "improved_recall")] == "regress"
    assert question_kinds[("M1", "improved_recall")] == "new"
    assert comparison.new_questions == ["M1"]
    assert comparison.removed_questions == ["X1"]
    # 0.00 差值不应进入逐题变化表
    assert ("G1", "naive_recall") not in question_kinds


def test_report_warns_on_k_mismatch_and_lists_regressions(tmp_path):
    old = _write(
        tmp_path / "old.md",
        _report_text(
            6,
            [("Recall@6", "0.800", "0.900", "+12.5%")],
            [("G1", "general", "1.00", "1.00", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4")],
        ),
    )
    new = _write(
        tmp_path / "new.md",
        _report_text(
            10,
            [("Recall@10", "0.800", "0.850", "+6.3%")],
            [("G1", "general", "1.00", "0.80", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4")],
        ),
    )
    before, after = parse_eval_report(old), parse_eval_report(new)
    comparison = compare_reports(before, after, threshold=0.01)

    report = build_diff_report(before, after, comparison, threshold=0.01)

    assert "两次评测的 k 不同" in report
    assert "k=6 → k=10" in report
    assert "| G1 | general | improved_recall | 1.000 | 0.800 | -0.200 | 退步 |" in report
    assert "缺失题：无" in report


def test_cli_fail_on_regression_returns_two_and_writes_file(tmp_path, capsys):
    old = _write(
        tmp_path / "old.md",
        _report_text(
            6,
            [("Recall@6", "0.900", "0.950", "+5.6%")],
            [("G1", "general", "1.00", "1.00", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4")],
        ),
    )
    new = _write(
        tmp_path / "new.md",
        _report_text(
            6,
            [("Recall@6", "0.900", "0.880", "-2.2%")],
            [("G1", "general", "1.00", "1.00", "0.50", "0.60", "0.70", "0.80", "0.90", "0.95", "4")],
        ),
    )
    out = tmp_path / "diff.md"

    code = run([str(old), str(new), "--output", str(out), "--fail-on-regression"])

    assert code == 2
    assert out.exists()
    assert "退步" in out.read_text(encoding="utf-8")
    assert "检测到 1 项退步" in capsys.readouterr().out


def test_cli_without_flag_returns_zero(tmp_path, capsys):
    old = _write(tmp_path / "old.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+12.5%")], []))
    new = _write(tmp_path / "new.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+12.5%")], []))

    assert run([str(old), str(new)]) == 0
    assert "# Literag 评测报告对比" in capsys.readouterr().out


def test_invalid_threshold_is_rejected(tmp_path):
    old = _write(tmp_path / "old.md", _report_text(6, [], []))
    new = _write(tmp_path / "new.md", _report_text(6, [], []))

    with pytest.raises(SystemExit):
        run([str(old), str(new), "--threshold", "-1"])


# ------------------------------------------------------------------ 口径指纹
def test_parse_reads_config_fingerprint(tmp_path):
    path = _write(
        tmp_path / "new.md",
        _report_text(6, [("Recall@6", "0.8", "0.9", "+12.5%")], [], fingerprint="186361f2fe07bb0d"),
    )
    report = parse_eval_report(path)
    assert report.fingerprint == {"schema": "literag.retrieval_config.v1", "hash": "186361f2fe07bb0d"}
    assert report.fingerprint_hash == "186361f2fe07bb0d"


def test_parse_of_old_report_has_no_fingerprint(tmp_path):
    """旧报告没有这一行——必须解析成 None，而不是猜一个值。"""
    path = _write(tmp_path / "old.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+12.5%")], []))
    assert parse_eval_report(path).fingerprint is None
    assert parse_eval_report(path).fingerprint_hash == ""


def test_diff_says_same_when_fingerprints_match(tmp_path):
    old = _write(tmp_path / "old.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+1%")], [], fingerprint="aaaa11112222"))
    new = _write(tmp_path / "new.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+1%")], [], fingerprint="aaaa11112222"))
    comparison = compare_reports(parse_eval_report(old), parse_eval_report(new))
    assert comparison.fingerprint_verdict == "same"
    text = build_diff_report(parse_eval_report(old), parse_eval_report(new), comparison, 0.005)
    assert "一致（aaaa11112222）" in text


def test_diff_warns_when_fingerprints_differ(tmp_path):
    old = _write(tmp_path / "old.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+1%")], [], fingerprint="aaaa11112222"))
    new = _write(tmp_path / "new.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+1%")], [], fingerprint="bbbb33334444"))
    comparison = compare_reports(parse_eval_report(old), parse_eval_report(new))
    assert comparison.fingerprint_verdict == "differ"
    text = build_diff_report(parse_eval_report(old), parse_eval_report(new), comparison, 0.005)
    assert "检索配置指纹不同" in text
    assert "不可直接当作能力提升/退步" in text


def test_diff_notes_missing_fingerprint_as_unknown(tmp_path):
    old = _write(tmp_path / "old.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+1%")], []))
    new = _write(tmp_path / "new.md", _report_text(6, [("Recall@6", "0.8", "0.9", "+1%")], [], fingerprint="bbbb33334444"))
    comparison = compare_reports(parse_eval_report(old), parse_eval_report(new))
    assert comparison.fingerprint_verdict == "unknown"
    text = build_diff_report(parse_eval_report(old), parse_eval_report(new), comparison, 0.005)
    assert "缺少检索配置指纹" in text
