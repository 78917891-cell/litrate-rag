"""一键验收脚本的契约测试。

脚本负责"如实报退出码"，所以先测它自己：阶段齐全、失败不中断、汇总退出码正确。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from scripts import verify


def test_build_steps_covers_all_gates():
    steps = verify.build_steps()

    assert [s.key for s in steps] == ["pytest", "tsc", "cli", "eval-diff", "retrieval-gate"]
    joined = " ".join(arg for step in steps for arg in step.cmd)

    assert "-m" in steps[0].cmd and "pytest" in steps[0].cmd
    assert "-p" in steps[0].cmd and "no:cacheprovider" in steps[0].cmd
    assert "tsc" in joined and "--noEmit" in joined
    assert "app.cli" in joined and "info" in joined
    assert "eval_diff.py" in joined and "--fail-on-regression" in joined
    # 检索门禁用 held_out + 基线对比：验收口径，且能挡住「召回悄悄掉了」
    assert "retrieval_gate.py" in joined and "--baseline" in joined
    assert "held_out" in joined
    assert "git" not in joined  # 验收脚本不推送、不打标签


def test_run_steps_continues_after_failure_and_reports_exit_code(tmp_path, capsys):
    steps = [
        verify.Step("a", "阶段 A", ["ok"], tmp_path),
        verify.Step("b", "阶段 B", ["fail"], tmp_path),
    ]
    calls = []

    def fake_runner(cmd, *, cwd, text, capture_output):
        calls.append((cmd, cwd, text, capture_output))
        return SimpleNamespace(
            returncode=0 if cmd[0] == "ok" else 7,
            stdout="stdout line\n",
            stderr="stderr line\n",
        )

    results = verify.run_steps(steps, runner=fake_runner)

    assert [r.returncode for r in results] == [0, 7]
    assert len(calls) == 2, "前一阶段失败不应阻断后续阶段"
    assert calls[0][1] == str(tmp_path)
    captured = capsys.readouterr().out
    assert "exit=7" in captured
    assert "stderr line" in captured


def test_main_returns_one_when_any_gate_fails(monkeypatch, capsys):
    steps = verify.build_steps()
    results = [
        verify.StepResult(step, 0 if step.key != "tsc" else 2, "")
        for step in steps
    ]

    monkeypatch.setattr(verify, "run_steps", lambda received: results)

    assert verify.main([]) == 1
    captured = capsys.readouterr().out
    assert "[FAIL] 前端 TypeScript 类型检查 (exit=2)" in captured
    assert "通过 4/5 项" in captured


def test_main_only_filters_known_gates(monkeypatch):
    seen = {}

    def fake_run(steps):
        seen["keys"] = [step.key for step in steps]
        return [verify.StepResult(step, 0, "") for step in steps]

    monkeypatch.setattr(verify, "run_steps", fake_run)

    assert verify.main(["--only", "pytest,tsc"]) == 0
    assert seen["keys"] == ["pytest", "tsc"]


def test_main_rejects_unknown_gate():
    with pytest.raises(SystemExit):
        verify.main(["--only", "deploy"])
