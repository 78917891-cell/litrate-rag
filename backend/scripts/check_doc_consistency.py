"""项目文档一致性扫描入口（借鉴 nature-skills/shared/scripts/check_consistency.py）。

在仓库任意目录执行：
    python backend/scripts/check_doc_consistency.py
    python backend/scripts/check_doc_consistency.py README.md docs/NATURE_SKILLS_BORROW.md
    python backend/scripts/check_doc_consistency.py --json
    python backend/scripts/check_doc_consistency.py --fail-on-findings

默认扫描 README.md 与 docs/*.md，检查三类纯机械可检的问题：
  1. 术语变体：同一术语组出现多种写法（默认 this study/... 与 standard deviation/SD/Std，
     可用 --term-group 'NAME=写法1|写法2' 补充项目专用术语组）
  2. 数值精度：同一数值出现不同小数位（如 29 与 29.0、0.775 与 0.7750）
  3. 单位混用：同一长度用不同单位书写（如 35 mm 与 3.5 cm）

输出都是"待核对"警告，不自动改写文档——命中后请打开上下文人工判断。
退出码：0 = 完成（未加 --fail-on-findings 时有发现也是 0）；1 = 有待核对项且加了 --fail-on-findings。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.pipelines.doc_consistency import (  # noqa: E402
    DEFAULT_TERM_GROUPS,
    DOC_CONSISTENCY_VERSION,
    parse_term_group,
    run_consistency_checks,
)


def default_targets() -> list[Path]:
    targets = [REPO_ROOT / "README.md"]
    docs = REPO_ROOT / "docs"
    if docs.is_dir():
        targets += sorted(docs.glob("*.md"))
    return [p for p in targets if p.is_file()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="扫描项目文档的术语变体、数值精度与等值单位不一致"
    )
    parser.add_argument("paths", nargs="*", type=Path,
                        help="待扫描文件（默认 README.md 与 docs/*.md）")
    parser.add_argument("--term-group", action="append", default=[],
                        metavar="NAME=写法1|写法2",
                        help="补充项目专用术语组，可重复")
    parser.add_argument("--no-default-term-groups", action="store_true",
                        help="关闭内置术语组（this study/... 与 standard deviation/SD/Std）")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--out", default="", help="把结果写成 JSON 文件")
    parser.add_argument("--fail-on-findings", action="store_true",
                        help="存在待核对项时返回退出码 1")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    paths = args.paths or default_targets()
    missing = [str(p) for p in paths if not Path(p).is_file()]
    if missing:
        print("文件不存在：" + "、".join(missing), file=sys.stderr)
        return 2

    sources = {
        str(Path(p).resolve().relative_to(REPO_ROOT)).replace("\\", "/")
        if Path(p).resolve().is_relative_to(REPO_ROOT) else str(p):
        Path(p).read_text(encoding="utf-8", errors="replace")
        for p in paths
    }
    groups: dict[str, tuple[str, ...]] = (
        {} if args.no_default_term_groups else dict(DEFAULT_TERM_GROUPS)
    )
    for raw in args.term_group:
        try:
            name, variants = parse_term_group(raw)
        except ValueError as exc:
            print(f"--term-group 非法：{exc}", file=sys.stderr)
            return 2
        groups[name] = variants

    findings = run_consistency_checks(sources, groups)
    payload = {
        "version": DOC_CONSISTENCY_VERSION,
        "files": list(sources),
        "findings": [f.to_dict() for f in findings],
    }

    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif findings:
        print(f"文档一致性扫描：{len(sources)} 个文件，{len(findings)} 项待核对（警告，需人工看上下文）")
        for finding in findings:
            print(f"[{finding.code}] {finding.message}")
            for item in finding.evidence[:6]:
                print(f"  {item}")
    else:
        print(f"文档一致性扫描：{len(sources)} 个文件，无机械可检的不一致。")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"已写出 {out}")

    return 1 if findings and args.fail_on_findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
