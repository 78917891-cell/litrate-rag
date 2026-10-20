"""评测题库完整性测试：防止题库本身腐化（改坏了比没评测更糟）。"""
import json
from pathlib import Path

EVAL_SET = Path(__file__).resolve().parent / "eval_set.json"
VALID_CATEGORIES = {"general", "figure", "formula", "cross_paper"}


def _load():
    return json.loads(EVAL_SET.read_text(encoding="utf-8"))


def test_size_and_categories():
    data = _load()
    qs = data["questions"]
    assert len(qs) == 20, "评测集应为 20 题"
    cats = {q["category"] for q in qs}
    assert cats <= VALID_CATEGORIES
    # 四类题型都有覆盖
    assert cats == VALID_CATEGORIES


def test_question_ids_unique():
    qs = _load()["questions"]
    ids = [q["id"] for q in qs]
    assert len(ids) == len(set(ids))


def test_every_question_has_expected():
    for q in _load()["questions"]:
        assert q["question"].strip(), f"{q['id']} 问题为空"
        assert q["expected"], f"{q['id']} 缺少期望证据"
        for exp in q["expected"]:
            assert exp.get("keywords"), f"{q['id']} 期望证据缺少关键词"


def test_cross_paper_questions_cover_both_papers():
    for q in _load()["questions"]:
        if q["category"] != "cross_paper":
            continue
        hints = {e.get("paper_hint") for e in q["expected"]}
        assert hints == {"Multi-Scale", "Token Merging"}, (
            f"{q['id']} 跨论文题必须覆盖两篇样本论文，实际 {hints}"
        )


def test_single_paper_questions_have_hint():
    for q in _load()["questions"]:
        if q["category"] == "cross_paper":
            continue
        assert q.get("paper_hint"), f"{q['id']} 缺少 paper_hint"
