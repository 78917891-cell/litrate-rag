"""数字收据工具的自检：清单与文档当前状态一致，且算式解析安全。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_numbers.py"


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location("check_numbers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # dataclasses 在 from __future__ annotations 下会按模块名反查类型，必须先注册
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_safe_calc_handles_arithmetic(checker):
    assert checker._safe_calc("(1.000-0.775)/0.775*100") == pytest.approx(29.032258, rel=1e-6)


def test_safe_calc_rejects_code_execution(checker):
    with pytest.raises(ValueError):
        checker._safe_calc("__import__('os').system('echo pwned')")


def test_same_allows_rounding_and_percent_tolerance(checker):
    assert checker._same("29.0", "29.032258064516135")
    assert not checker._same("369", "368")


def test_manifest_claims_match_current_files(checker):
    # --no-run 语义：不重跑命令，但文档的当前值必须与登记值一致
    results = checker.run_checks(run=False)
    assert results
    blocked = [r for r in results if r.status == "BLOCKED"]
    assert blocked == [], [r.detail for r in blocked]
