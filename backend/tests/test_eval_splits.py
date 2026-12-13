"""评测集 dev / held_out 划分测试（借鉴 paper-qa 附带的 LitQA2 train/eval/test 拆分）。

两类不变量：
1. 划分必须**覆盖全量且互不重叠**——重复会让同一题在总分里算两次，漏题会让分支悄悄变少；
2. 加了划分之后，报告仍能被 `eval_diff` 正常解析——新加的小节用编号 0，
   不去动 eval_diff 依赖的 `## 1.` / `## 3.`。
"""
from __future__ import annotations

import json

import pytest

from scripts import eval_splits
from scripts.check_splits import main as check_splits_main
from scripts.eval_diff import parse_eval_report
from scripts.evaluate import QuestionResult, build_report
from scripts.eval_splits import (
    ALL,
    DEV,
    HELD_OUT,
    filter_questions,
    ids_for,
    load_eval_set,
    load_splits,
    split_summary,
    validate,
)


def _questions():
    return load_eval_set()["questions"]


def _doc(dev: list[str], held_out: list[str], size: dict | None = None) -> dict:
    doc = {"meta": {"version": "split-v1"}, "splits": {DEV: dev, HELD_OUT: held_out}}
    if size is not None:
        doc["meta"]["size"] = size
    return doc


# ------------------------------------------------------------------ 真文件校验
def test_shipped_split_is_valid():
    assert validate(load_splits(), _questions()) == []


def test_shipped_split_sizes_are_12_and_8():
    summary = split_summary(load_splits(), _questions())
    assert summary[DEV]["total"] == 12
    assert summary[HELD_OUT]["total"] == 8


def test_both_splits_cover_all_four_categories():
    summary = split_summary(load_splits(), _questions())
    cats = set(_questions()[0]) and {q["category"] for q in _questions()}
    for name in (DEV, HELD_OUT):
        assert set(summary[name]["by_category"]) == cats


def test_splits_do_not_overlap():
    doc = load_splits()
    dev, held = set(ids_for(DEV, doc)), set(ids_for(HELD_OUT, doc))
    assert dev & held == set()
    assert dev | held == {q["id"] for q in _questions()}


# ------------------------------------------------------------------ 失败场景
def test_duplicate_id_is_reported():
    doc = _doc(["G1", "G2", "G1"], ["G3", "G4", "G5", "F1", "F2", "F3", "M1", "M2", "M3", "X1", "X2", "X3", "X4", "X5", "F4", "F5", "M4", "M5"])
    errors = validate(doc, _questions())
    assert any("G1" in e and "同时出现在" in e for e in errors)


def test_missing_id_is_reported():
    doc = load_splits()
    doc["splits"][DEV] = [q for q in doc["splits"][DEV] if q != "G1"]
    errors = validate(doc, _questions())
    assert any("G1" in e and "未出现" in e for e in errors)


def test_unknown_id_is_reported():
    doc = load_splits()
    doc["splits"][HELD_OUT] = [*doc["splits"][HELD_OUT], "Z9"]
    errors = validate(doc, _questions())
    assert any("Z9" in e for e in errors)


def test_category_gap_is_reported():
    # 把 held_out 里的公式题全挪到 dev：held_out 就只剩三类，公式指标在它上面是空的
    doc = load_splits()
    held = [q for q in doc["splits"][HELD_OUT] if not q.startswith("M")]
    doc["splits"][HELD_OUT] = held
    doc["splits"][DEV] = [*doc["splits"][DEV], "M4", "M5"]
    doc["meta"]["size"] = {DEV: 14, HELD_OUT: 6}
    errors = validate(doc, _questions())
    assert any("缺少类别" in e and "formula" in e for e in errors)


def test_declared_size_mismatch_is_reported():
    errors = validate(_doc(["G1"], ["G2"], size={DEV: 12, HELD_OUT: 8}), _questions())
    assert any("meta.size" in e for e in errors)


def test_unknown_split_name_is_reported():
    doc = load_splits()
    doc["splits"]["train"] = ["G1"]
    errors = validate(doc, _questions())
    assert any("train" in e for e in errors)


# ------------------------------------------------------------------ 筛题
def test_filter_questions_preserves_eval_set_order():
    questions = _questions()
    dev = filter_questions(questions, DEV)
    assert [q["id"] for q in dev] == ["G1", "G2", "G3", "F1", "F2", "F3", "M1", "M2", "M3", "X1", "X2", "X3"]


def test_filter_questions_all_returns_everything():
    questions = _questions()
    assert filter_questions(questions, ALL) == questions


def test_ids_for_all_is_rejected():
    # ALL 不对应具体题号：静默返回全量会让调用方误以为拿到了某个划分
    with pytest.raises(ValueError):
        ids_for(ALL, load_splits())


# ------------------------------------------------------------------ 报告与 CLI
def _fake_results(n: int = 3) -> list[QuestionResult]:
    return [
        QuestionResult(
            qid=f"G{i + 1}", category="general", question=f"问题{i + 1}",
            naive_recall=0.5, improved_recall=1.0,
            naive_ndcg=0.4, improved_ndcg=0.9,
            naive_precision=0.3, improved_precision=0.8,
            naive_mrr=0.5, improved_mrr=1.0,
            naive_hit=1.0, improved_hit=1.0,
            faithfulness=0.8, citation_accuracy=1.0,
            numeric_fidelity=1.0, answer_relevancy=0.7,
            answer="答案", n_evidence=4, n_sentences=2,
        )
        for i in range(n)
    ]


def test_report_contains_split_section_and_run_label(tmp_path):
    text = build_report(_fake_results(), 6, load_eval_set()["meta"], split=DEV)
    assert "## 0. 评测集划分（dev / held_out）" in text
    assert "本轮运行：dev（调参用）" in text
    assert "G1, G2, G3" in text


def test_report_without_split_warns_it_is_not_a_final_score():
    text = build_report(_fake_results(), 6, load_eval_set()["meta"])
    assert "不能**当最终成绩" in text or "不能" in text


def test_report_with_split_still_parses_with_eval_diff(tmp_path):
    out = tmp_path / "report.md"
    out.write_text(
        build_report(_fake_results(), 6, load_eval_set()["meta"], split=HELD_OUT),
        encoding="utf-8",
    )
    parsed = parse_eval_report(out)
    assert parsed.top_k == 6
    # eval_diff 必须还能读到总体指标与逐题明细，否则加划分就把对比工具打坏了
    assert parsed.overall[("improved", "Recall@k")] == 1.0
    assert "G1" in parsed.questions


def test_check_splits_cli_passes(capsys):
    assert check_splits_main([]) == 0
    assert "[PASS]" in capsys.readouterr().out


def test_check_splits_cli_fails_on_broken_doc(tmp_path, monkeypatch):
    broken = tmp_path / "eval_splits.json"
    broken.write_text(json.dumps(_doc(["G1"], ["G2"]), ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(eval_splits, "SPLITS_PATH", broken)
    monkeypatch.setattr("scripts.check_splits.load_splits", lambda: json.loads(broken.read_text(encoding="utf-8")))
    assert check_splits_main([]) == 1
