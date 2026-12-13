"""一键验收：用真实退出码串起后端、前端、CLI 和评测报告对比。

设计原则：
  - 不修改业务数据，不启动服务，不联网安装依赖；
  - 每一阶段都打印命令、工作目录与真实退出码，失败不掩盖；
  - 全部阶段都跑完再汇总，便于一次看到所有问题。

用法（仓库任意目录执行）：
    python backend/scripts/verify.py
    python backend/scripts/verify.py --only pytest,tsc
"""
from __future__ import annotations

import argparse
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
FRONTEND = REPO_ROOT / "frontend"
EVAL_REPORT = REPO_ROOT / "docs" / "EVAL_REPORT.md"
RETRIEVAL_BASELINE = REPO_ROOT / "docs" / "RETRIEVAL_BASELINE.json"

Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class Step:
    key: str
    name: str
    cmd: list[str]
    cwd: Path


@dataclass(frozen=True)
class StepResult:
    step: Step
    returncode: int
    output: str


def _npx() -> str:
    """Windows 下优先找 npx.cmd，避免 subprocess 找不到 shell 别名。"""
    for candidate in ("npx.cmd", "npx"):
        found = shutil.which(candidate)
        if found:
            return found
    return "npx"  # 找不到也保留命令，让 subprocess 报清晰错误


def build_steps() -> list[Step]:
    return [
        Step(
            key="pytest",
            name="后端 pytest",
            cmd=[sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "tests", "-q"],
            cwd=BACKEND,
        ),
        Step(
            key="tsc",
            name="前端 TypeScript 类型检查",
            cmd=[_npx(), "tsc", "--noEmit"],
            cwd=FRONTEND,
        ),
        Step(
            key="cli",
            name="CLI 运行时能力",
            cmd=[sys.executable, "-m", "app.cli", "info"],
            cwd=BACKEND,
        ),
        Step(
            key="eval-diff",
            name="eval-diff 自比冒烟",
            cmd=[
                sys.executable,
                str(BACKEND / "scripts" / "eval_diff.py"),
                str(EVAL_REPORT),
                str(EVAL_REPORT),
                "--threshold",
                "0.005",
                "--fail-on-regression",
            ],
            cwd=REPO_ROOT,
        ),
        # 检索质量门禁：只跑检索、不生成，几十秒即可判定「召回有没有塌」。
        # 用 held_out + 基线对比：这是验收口径，且能挡住「改完代码分数悄悄掉了」。
        Step(
            key="retrieval-gate",
            name="检索质量门禁（held_out）",
            cmd=[
                sys.executable,
                str(BACKEND / "scripts" / "retrieval_gate.py"),
                "--split",
                "held_out",
                "--baseline",
                str(RETRIEVAL_BASELINE),
            ],
            cwd=BACKEND,
        ),
    ]


def run_steps(steps: Sequence[Step], runner: Runner = subprocess.run) -> list[StepResult]:
    """逐项执行并汇总；单项失败不阻断后续阶段。"""
    results: list[StepResult] = []
    for step in steps:
        print(f"\n===== {step.name} =====")
        print(f"$ {shlex.join(step.cmd)}    # cwd={step.cwd}")
        proc = runner(step.cmd, cwd=str(step.cwd), text=True, capture_output=True)
        output = "\n".join(part for part in (proc.stdout, proc.stderr) if part).rstrip()
        if output:
            print(output)
        print(f"exit={proc.returncode}")
        results.append(StepResult(step=step, returncode=proc.returncode, output=output))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Literag 一键验收")
    parser.add_argument(
        "--only",
        help="只跑指定阶段，逗号分隔：pytest,tsc,cli,eval-diff,retrieval-gate",
    )
    args = parser.parse_args(argv)

    steps = build_steps()
    if args.only:
        wanted = {item.strip() for item in args.only.split(",") if item.strip()}
        known = {step.key for step in steps}
        unknown = wanted - known
        if unknown:
            parser.error(f"未知阶段：{', '.join(sorted(unknown))}；可选：{', '.join(sorted(known))}")
        steps = [step for step in steps if step.key in wanted]

    results = run_steps(steps)
    print("\n===== 验收汇总 =====")
    for result in results:
        status = "PASS" if result.returncode == 0 else "FAIL"
        print(f"[{status}] {result.step.name} (exit={result.returncode})")

    failed = [r for r in results if r.returncode != 0]
    print(f"通过 {len(results) - len(failed)}/{len(results)} 项")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
