"""评测集划分校验：dev / held_out 是否覆盖全量、是否重复、是否分层。

用法（在 backend 目录执行）：
    python scripts/check_splits.py          # 打印划分表，不通过时退出码 1
    python scripts/check_splits.py --quiet

这个脚本存在的意义：划分文件是纯手写的 JSON，最容易出的错是「加了一道新题忘了归入划分」
和「同一题被挪进两个划分」。这两种错在跑评测时不会报错——只会让分数悄悄算错。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.eval_splits import (  # noqa: E402
    SPLIT_LABELS,
    SPLIT_NAMES,
    load_eval_set,
    load_splits,
    split_summary,
    validate,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验评测集 dev / held_out 划分")
    parser.add_argument("--quiet", action="store_true", help="只输出结论行")
    args = parser.parse_args(argv)

    eval_doc = load_eval_set()
    questions = eval_doc["questions"]
    splits_doc = load_splits()
    errors = validate(splits_doc, questions)
    summary = split_summary(splits_doc, questions)
    meta = splits_doc.get("meta") or {}

    if not args.quiet:
        print("=== 评测集划分 ===")
        print(f"  评测集：{eval_doc.get('meta', {}).get('name', '')}（{len(questions)} 题）")
        print(f"  规则：{meta.get('rule', '（未说明）')}")
        for name in SPLIT_NAMES:
            item = summary[name]
            cats = "、".join(f"{k} {v}" for k, v in sorted(item["by_category"].items()))
            print(f"  {name:10s} {item['total']:2d} 题（{cats}）｜{SPLIT_LABELS[name]}")
            print(f"  {'':10s} {', '.join(item['ids'])}")
        total = sum(summary[n]["total"] for n in SPLIT_NAMES)
        print(f"  {'覆盖':10s} {total}/{len(questions)} 题")

    if errors:
        print("\n[FAIL] 划分不合法：")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("\n[PASS] 划分合法：覆盖全量、无重复、四类题型在两个划分里都有")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
