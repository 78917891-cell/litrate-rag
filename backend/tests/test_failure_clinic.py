"""失败模式归因：规则优先、LLM 精修可回退。"""
from __future__ import annotations

from app.pipelines.failure_clinic import (
    FAILURE_PATTERNS,
    diagnose,
    diagnose_many,
    parse_refinement,
)


def test_error_type_takes_priority():
    result = diagnose({"error_type": "figure", "comment": "方法很好", "question": "这张图讲的是？"})
    assert result.primary == "P07"
    assert "VLM" in result.minimal_fix or "选图" in result.minimal_fix


def test_keyword_fallback_when_no_error_type():
    result = diagnose({"error_type": "", "comment": "服务启动后前几分钟 5xx", "question": ""})
    assert result.primary == "P10"
    assert "二次进程" in result.minimal_fix or "ensure_dirs" in result.minimal_fix


def test_unknown_input_falls_back_to_evaluation_gap():
    result = diagnose({"error_type": "", "comment": "", "question": ""})
    assert result.primary == "P09"
    assert result.secondary == []


def test_secondary_candidates_exclude_primary():
    result = diagnose({"error_type": "hallucination", "comment": "指标 45.2 与原文不符，页码也写错了"})
    assert result.primary == "P01"
    assert "P02" in result.secondary


def test_diagnose_many_counts_patterns():
    records = [
        {"feedback_id": "f1", "error_type": "hallucination", "comment": ""},
        {"feedback_id": "f2", "error_type": "hallucination", "comment": ""},
        {"feedback_id": "f3", "error_type": "figure", "comment": ""},
    ]
    report = diagnose_many(records)
    assert report["version"] == "clinic-v1"
    assert report["total"] == 3
    assert report["by_pattern"] == {"P01": 2, "P07": 1}
    assert all("minimal_fix" in item for item in report["items"])


def test_parse_refinement_rejects_unknown_pattern_and_bad_json():
    base = diagnose({"error_type": "metric"})
    assert parse_refinement("不是 JSON", base) == base
    assert parse_refinement('{"primary":"P99","minimal_fix":"随便"}', base) == base
    assert parse_refinement('{"primary":"P03","minimal_fix":""}', base) == base


def test_parse_refinement_accepts_known_pattern():
    base = diagnose({"error_type": "metric"})
    refined = parse_refinement('{"primary":"P03","minimal_fix":"核对 embedding identity"}', base)
    assert refined.primary == "P03"
    assert refined.name == FAILURE_PATTERNS["P03"].name
    assert refined.minimal_fix == "核对 embedding identity"
