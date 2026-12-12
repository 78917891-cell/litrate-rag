"""逐条证据分级与拒答门禁测试。"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.adapters.llm import LLMResult
from app.pipelines.evidence_grading import (
    GRADING_PROMPT_VERSION,
    build_grading_messages,
    filter_irrelevant,
    parse_grading,
)
from app.schemas.chat import Evidence, StageInfo
from app.services.generation import GenerationService


def _evidence(ref: str) -> Evidence:
    return Evidence(evidence_id=ref[2:], citation_ref=ref, text="证据原文", paper_id="p1")


def test_parse_grading_accepts_json_and_code_fence():
    text = '```json\n{"grades":[{"ref":"E1","label":"relevant"},{"ref":"E2","label":"irrelevant"}]}\n```'
    grades = parse_grading(text, ["E1", "E2"])
    assert grades["E1"].label == "relevant"
    assert grades["E2"].label == "irrelevant"


def test_parse_grading_accepts_chinese_labels_and_ignores_unknown_refs():
    grades = parse_grading(
        '{"grades":[{"ref":"E3","label":"不相关"},{"ref":"E9","label":"irrelevant"}]}',
        ["E1", "E2", "E3"],
    )
    assert set(grades) == {"E3"}
    assert grades["E3"].label == "irrelevant"


def test_parse_grading_failure_is_conservative():
    assert parse_grading("模型输出乱了", ["E1", "E2"]) == {}


def test_filter_drops_irrelevant_keeps_ambiguous_and_missing():
    grades = parse_grading(
        '{"grades":[{"ref":"E1","label":"irrelevant"},{"ref":"E2","label":"ambiguous"}]}',
        ["E1", "E2", "E3"],
    )
    kept, report = filter_irrelevant(["E1", "E2", "E3"], grades)
    assert kept == ["E2", "E3"], "存疑与未分级证据都必须保留"
    assert report["dropped"] == 1
    assert report["ambiguous"] == ["E2"]
    assert report["prompt_version"] == GRADING_PROMPT_VERSION


def test_grading_messages_carry_question_and_numbered_blocks():
    msgs = build_grading_messages("mIoU 是多少", ["[E1] mIoU 45.2", "[E2] 无关段落"])
    body = msgs[1].parts[0].text
    assert "mIoU 是多少" in body
    assert "[E1] mIoU 45.2" in body
    assert "[E2] 无关段落" in body


class _AllIrrelevantLLM:
    is_stub = False
    model = "fake"

    async def chat(self, messages, **kwargs):
        return LLMResult(
            text='{"grades":[{"ref":"E1","label":"irrelevant","reason":"跑题"}]}',
            provider="fake", model="fake",
        )


def test_grading_drops_all_irrelevant_evidence_and_records_stage():
    container = SimpleNamespace(
        settings=SimpleNamespace(EVIDENCE_GRADING_ENABLED=True),
        llm=_AllIrrelevantLLM(),
        devlog=SimpleNamespace(record=lambda *a, **kw: None),
    )
    service = GenerationService(container)  # type: ignore[arg-type]
    stages: list[StageInfo] = []
    evidences, blocks, report = asyncio.run(
        service._grade_evidences("问题", [_evidence("[E1]")], ["[E1] 原文"], stages)
    )
    assert evidences == []
    assert blocks == []
    assert report["dropped"] == 1
    assert any(s.name == "evidence_grading" and "剔除 1 条" in s.detail for s in stages)


def test_grading_skipped_in_stub_mode():
    llm = _AllIrrelevantLLM()
    llm.is_stub = True
    container = SimpleNamespace(
        settings=SimpleNamespace(EVIDENCE_GRADING_ENABLED=True),
        llm=llm,
        devlog=SimpleNamespace(record=lambda *a, **kw: None),
    )
    service = GenerationService(container)  # type: ignore[arg-type]
    stages: list[StageInfo] = []
    ev = [_evidence("[E1]")]
    kept, blocks, report = asyncio.run(service._grade_evidences("问题", ev, ["[E1] 原文"], stages))
    assert kept == ev
    assert blocks == ["[E1] 原文"]
    assert report["skipped"] is True
