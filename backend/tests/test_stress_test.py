"""并发压测脚本自身的回归：小样本跑通，锁定报告口径与隔离性判据。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND / "scripts" / "stress_test.py"


def test_stress_script_writes_report_and_passes_isolation():
    out = Path(tempfile.mkdtemp(prefix="literag-stress-check-")) / "report.json"
    proc = subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--requests", "8", "--concurrency", "3", "--chaos", "0.25",
            "--out", str(out),
        ],
        cwd=BACKEND, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "非验收指标" in proc.stdout
    assert "未实现" in proc.stdout  # 没做请求级限流，不能拿压测通过冒充限流生效

    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["schema"] == "literag.stress.v1"
    assert report["config"]["requests"] == 8
    assert report["verdict"]["stress_only_not_acceptance"] is True
    assert report["verdict"]["passed"] is True
    assert report["load"]["ok"] == 8 and report["load"]["error_rate"] == 0.0
    assert report["retry"]["succeeded"] == report["retry"]["total"]
    assert report["isolation"]["passed"] is True
    assert report["isolation"]["event_request_id_leaks"] == 0
    assert report["rate_limit"]["request_level_limiter"] is False
