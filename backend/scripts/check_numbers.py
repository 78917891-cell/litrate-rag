"""数字收据校验（借鉴 Notary：No receipt, no number）。

背景：本项目曾在报告里长期保留「301 项单测 / 37 项断言」，而实际已是 369 项、
37 项断言脚本根本不在仓库里。文档数字与代码/命令输出脱节，是交赛材料最容易被
抓到的硬伤。本脚本把关键数字登记为 claim + receipt，每次提交前重跑：

    python backend/scripts/check_numbers.py
    python backend/scripts/check_numbers.py --no-run   # 只核对文件，不重跑命令
    python backend/scripts/check_numbers.py --json

收据类型：
  cmd  —— 重跑命令，检查退出码与输出里的原文片段；
  file —— 检查引用文字是否仍在指定文件中（文件改了，收据自动过期）；
  calc —— 用受限 AST 重算算术，浮点数按 1% 容差比较。

退出码：0 = 全部有据；1 = 存在 BLOCKED；2 = 清单本身不可读。
"""
from __future__ import annotations

import argparse
import ast
import json
import operator
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = REPO_ROOT / "docs" / "NUMBER_RECEIPTS.json"

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
_UNARYOPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


@dataclass
class Result:
    key: str
    status: str
    detail: str
    fix: str = ""


def _safe_calc(expression: str) -> float:
    """只放行数字与四则运算，绝不 eval 任意代码。"""
    node = ast.parse(expression, mode="eval").body

    def walk(n: ast.AST) -> float:
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _BINOPS:
            return float(_BINOPS[type(n.op)](walk(n.left), walk(n.right)))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNARYOPS:
            return float(_UNARYOPS[type(n.op)](walk(n.operand)))
        raise ValueError(f"不允许的表达式节点：{type(n).__name__}")

    return walk(node)


def _same(value: str, expected: str) -> bool:
    a, b = str(value).strip(), str(expected).strip()
    if a == b:
        return True
    # 整数必须精确相等；容差只给带小数点的浮点读数，否则 369 会把 368 也放过
    if "." not in a and "." not in b:
        return False
    try:
        fa, fb = float(a), float(b)
    except ValueError:
        return False
    tolerance = max(1e-9, abs(fb) * 0.01)
    return abs(fa - fb) <= tolerance


def _run_command(receipt: dict[str, Any]) -> tuple[bool, str]:
    command = shlex.split(str(receipt.get("command") or ""))
    if not command:
        return False, "收据缺少 command"
    if command[0] in ("python", "python3"):
        command[0] = sys.executable
    cwd = REPO_ROOT / str(receipt.get("cwd") or ".")
    try:
        proc = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=600,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"命令执行失败：{exc}"
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    want_exit = int(receipt.get("expected_exit", 0))
    if proc.returncode != want_exit:
        return False, f"退出码 {proc.returncode}，期望 {want_exit}"
    quote = str(receipt.get("quote") or "")
    if quote and quote not in output:
        tail = " / ".join(output.strip().splitlines()[-2:])[:160]
        return False, f"输出中找不到片段 {quote!r}；末尾：{tail}"
    return True, f"exit={proc.returncode}，命中 {quote!r}"


def _check_one(claim: dict[str, Any], *, run: bool) -> Result:
    key = str(claim.get("id") or "<无 id>")
    rel = str(claim.get("file") or "")
    path = REPO_ROOT / rel
    if not path.is_file():
        return Result(key, "BLOCKED", f"声明所在文件不存在：{rel}", "补齐文件或删除该声明")
    pattern = str(claim.get("pattern") or "")
    try:
        match = re.search(pattern, path.read_text(encoding="utf-8", errors="replace"))
    except re.error as exc:
        return Result(key, "BLOCKED", f"正则非法：{exc}", "修正 NUMBER_RECEIPTS.json")
    if not match:
        return Result(key, "BLOCKED", f"{rel} 中找不到 pattern：{pattern}", "数字被改写或删除，同步更新收据")
    found = list(match.groups()) if match.groups() else [match.group(0)]
    expected = [str(x) for x in claim.get("expected", [])]
    if len(found) != len(expected):
        return Result(key, "BLOCKED", f"捕获 {len(found)} 个值，期望 {len(expected)} 个", "检查 pattern 的捕获组")
    mismatched = [(v, e) for v, e in zip(found, expected) if not _same(v, e)]
    if mismatched:
        pairs = "、".join(f"实际 {v} != 期望 {e}" for v, e in mismatched)
        return Result(key, "BLOCKED", f"{rel}: {pairs}", "数字变了：先确认真实值，再同步文档与收据")

    receipt = claim.get("receipt") or {}
    kind = str(receipt.get("kind") or "")
    if kind == "cmd":
        if not run:
            return Result(key, "WARN", f"{rel}: 当前值 {found}，命令未重跑（--no-run）")
        ok, detail = _run_command(receipt)
        return Result(key, "PASS" if ok else "BLOCKED", f"{rel}: {found}；{detail}",
                      "" if ok else "命令输出与文档数字不一致，以命令实测值为准")
    if kind == "file":
        target = REPO_ROOT / str(receipt.get("file") or "")
        quote = str(receipt.get("quote") or "")
        if not target.is_file() or quote not in target.read_text(encoding="utf-8", errors="replace"):
            return Result(key, "BLOCKED", f"{rel}: {found}；引用文件已变，找不到 {quote!r}",
                          "收据已过期：重新核对来源后更新 quote")
        return Result(key, "PASS", f"{rel}: {found}；来源 {receipt['file']} 命中原文")
    if kind == "calc":
        try:
            actual = _safe_calc(str(receipt.get("expression") or ""))
        except (ValueError, SyntaxError, ZeroDivisionError) as exc:
            return Result(key, "BLOCKED", f"{rel}: 算式非法：{exc}", "改用数字与四则运算")
        want = float(receipt.get("expected", 0))
        ok = abs(actual - want) <= max(1e-9, abs(want) * 0.01)
        return Result(key, "PASS" if ok else "BLOCKED",
                      f"{rel}: {found}；重算 {actual:.4f} vs {want}",
                      "" if ok else "算式结果与登记值不符")
    return Result(key, "BLOCKED", f"{rel}: 未知收据类型 {kind!r}", "使用 cmd / file / calc")


def run_checks(*, run: bool) -> list[Result]:
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [Result("manifest", "BLOCKED", f"清单不可读：{exc}", "检查 docs/NUMBER_RECEIPTS.json")]
    claims = data.get("claims") or []
    if not isinstance(claims, list) or not claims:
        return [Result("manifest", "BLOCKED", "清单 claims 为空", "登记至少一条关键数字声明")]
    return [_check_one(c, run=run) for c in claims if isinstance(c, dict)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查文档数字是否有可核查收据")
    parser.add_argument("--no-run", action="store_true", help="不重跑 cmd 收据（快速模式）")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args(argv)

    results = run_checks(run=not args.no_run)
    blocked = [r for r in results if r.status == "BLOCKED"]
    if args.json:
        print(json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(f"[{r.status:<7}] {r.key}: {r.detail}")
            if r.fix and r.status != "PASS":
                print(f"          → {r.fix}")
        print()
        print(f"PASS {sum(r.status == 'PASS' for r in results)} / "
              f"WARN {sum(r.status == 'WARN' for r in results)} / BLOCKED {len(blocked)}")
    return 2 if any(r.key == "manifest" for r in blocked) else (1 if blocked else 0)


if __name__ == "__main__":
    raise SystemExit(main())
