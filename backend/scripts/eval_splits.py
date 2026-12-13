"""评测集 dev / held-out 划分（借鉴 paper-qa 附带的 LitQA2 train / eval / test 拆分）。

**为什么必须拆**：20 题全用来调参，等于拿考卷当练习题。每次改完代码分数都涨，
但涨的是对这套题的拟合程度，不是系统能力。拆开之后，dev 用来调参与做 Bad Case 归因，
held_out 只在最终验收跑一次，且跑完不据此回头改参数——这条纪律比划分本身更重要。

**划分规则**（见 `tests/eval_splits.json` 的 `meta.rule`）：
按类别分层，general / figure / formula / cross_paper 四类各自按题号取前 3 题进 dev、
后 2 题进 held_out，共 12 / 8。分层是为了避免「held_out 恰好没有公式题」这种划分噪声；
按题号而不打乱，是为了任何人都能照着规则手工复现这份划分。

纯文件校验，无模型、无数据库依赖，可在 CI 里跑。
"""

from __future__ import annotations

import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
EVAL_SET_PATH = BACKEND_ROOT / "tests" / "eval_set.json"
SPLITS_PATH = BACKEND_ROOT / "tests" / "eval_splits.json"

DEV = "dev"
HELD_OUT = "held_out"
ALL = "all"
SPLIT_NAMES: tuple[str, ...] = (DEV, HELD_OUT)
# `--split` 的合法取值：两个真实划分 + 「全部」（不划分，仅用于总览）
SPLIT_CHOICES: tuple[str, ...] = (*SPLIT_NAMES, ALL)

SPLIT_LABELS = {DEV: "dev（调参用）", HELD_OUT: "held_out（最终验收用）", ALL: "全部"}


def load_eval_set(path: str | Path | None = None) -> dict:
    target = Path(path) if path else EVAL_SET_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def load_splits(path: str | Path | None = None) -> dict:
    target = Path(path) if path else SPLITS_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def validate(splits_doc: dict, questions: list[dict]) -> list[str]:
    """返回问题清单，空列表表示通过。所有检查都是「能被人工照着复核」的硬规则。"""
    errors: list[str] = []
    splits = splits_doc.get("splits") or {}
    ids = [q["id"] for q in questions]
    known = set(ids)

    if not splits:
        return ["划分文件里没有任何划分（splits 为空）"]

    for name in splits:
        if name not in SPLIT_NAMES:
            errors.append(f"未知划分名「{name}」，只允许：{', '.join(SPLIT_NAMES)}")
    for name in SPLIT_NAMES:
        if not splits.get(name):
            errors.append(f"缺少划分「{name}」或其题号为空")

    # 每个题号必须恰好出现一次：重复会让同一题在两个划分里各算一次，总分被稀释
    seen: dict[str, list[str]] = {}
    for name, members in splits.items():
        for qid in members:
            if qid not in known:
                errors.append(f"划分「{name}」里含评测集中不存在的题号 {qid}")
            seen.setdefault(qid, []).append(name)
    for qid in ids:
        where = seen.get(qid, [])
        if not where:
            errors.append(f"题号 {qid} 未出现在任何划分里（划分没覆盖全量）")
        elif len(where) > 1:
            errors.append(f"题号 {qid} 同时出现在 {'、'.join(where)} 里")

    # 分层：每个类别在两个划分里都要有，否则某一类的指标在某个划分上是空的
    all_cats = {q.get("category", "") for q in questions}
    cat_of = {q["id"]: q.get("category", "") for q in questions}
    for name in SPLIT_NAMES:
        present = {cat_of.get(qid, "") for qid in (splits.get(name) or [])}
        missing = all_cats - present
        if missing:
            errors.append(f"划分「{name}」缺少类别：{'、'.join(sorted(missing))}")

    # meta.size 与实际题数一致，避免文档里写着 12/8、文件里却是 10/10
    declared = (splits_doc.get("meta") or {}).get("size") or {}
    for name, n in declared.items():
        actual = len(splits.get(name) or [])
        if n != actual:
            errors.append(f"meta.size 声明「{name}」为 {n} 题，实际 {actual} 题")

    return errors


def ids_for(split: str, splits_doc: dict) -> list[str]:
    if split == ALL:
        raise ValueError("ALL 不对应具体题号，请直接用评测集全量")
    return list((splits_doc.get("splits") or {}).get(split) or [])


def filter_questions(questions: list[dict], split: str, splits_doc: dict | None = None) -> list[dict]:
    """按划分筛题，保持评测集原始顺序（便于和旧报告逐题对照）。"""
    if split in ("", None, ALL):
        return list(questions)
    doc = splits_doc if splits_doc is not None else load_splits()
    keep = set(ids_for(split, doc))
    return [q for q in questions if q["id"] in keep]


def split_summary(splits_doc: dict, questions: list[dict]) -> dict:
    """每个划分的题数 + 分题型题数，给报告和 CLI 打印用。"""
    cat_of = {q["id"]: q.get("category", "") for q in questions}
    out: dict[str, dict] = {}
    for name in SPLIT_NAMES:
        members = ids_for(name, splits_doc)
        by_cat: dict[str, int] = {}
        for qid in members:
            cat = cat_of.get(qid, "")
            by_cat[cat] = by_cat.get(cat, 0) + 1
        out[name] = {"total": len(members), "by_category": by_cat, "ids": members}
    return out


__all__ = [
    "DEV",
    "HELD_OUT",
    "ALL",
    "SPLIT_NAMES",
    "SPLIT_CHOICES",
    "SPLIT_LABELS",
    "EVAL_SET_PATH",
    "SPLITS_PATH",
    "load_eval_set",
    "load_splits",
    "validate",
    "ids_for",
    "filter_questions",
    "split_summary",
]
