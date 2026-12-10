"""Agentic 证据充分性门禁的契约测试。"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.adapters.llm import LLMResult
from app.domain.entities import Chunk, ElementType, Hit
from app.pipelines.agentic import build_sufficiency_messages, parse_sufficiency
from app.schemas.chat import ChatRequest, StageInfo
from app.services.generation import GenerationService, _merge_hits
from app.services.retrieval import RetrievalOutcome


def _hit(cid: str) -> Hit:
    return Hit(chunk=Chunk(chunk_id=cid, paper_id="p1", text="t", element_type=ElementType.text))


def test_parse_sufficiency_accepts_json_and_code_fence():
    v = parse_sufficiency('```json\n{"sufficient": false, "reason": "缺数值", "rewrite": "mIoU ablation"}\n```')
    assert v.sufficient is False
    assert v.reason == "缺数值"
    assert v.rewrite == "mIoU ablation"


def test_parse_sufficiency_falls_back_to_key_value():
    v = parse_sufficiency("sufficient: false\nreason: 图表结论缺失\nrewrite: Figure 3 mIoU")
    assert v.sufficient is False
    assert v.rewrite == "Figure 3 mIoU"


def test_parse_sufficiency_invalid_output_defaults_to_no_retry():
    v = parse_sufficiency("我不知道")
    assert v.sufficient is True
    assert v.rewrite == ""


def test_sufficiency_messages_include_question_and_evidence():
    msgs = build_sufficiency_messages("mIoU 是多少", ["[E1] mIoU 45.2"])
    assert "mIoU 是多少" in msgs[1].parts[0].text
    assert "[E1] mIoU 45.2" in msgs[1].parts[0].text


def test_merge_hits_prefers_retry_and_dedups_by_chunk_id():
    merged = _merge_hits([_hit("c2"), _hit("c3")], [_hit("c1"), _hit("c2")])
    assert [h.chunk.chunk_id for h in merged] == ["c2", "c3", "c1"]


class _FakeLLM:
    is_stub = False
    model = "fake"
    name = "fake"

    async def chat(self, messages, **kwargs):
        return LLMResult(
            text='{"sufficient": false, "reason": "缺消融数值", "rewrite": "ablation mIoU"}',
            provider="fake",
            model="fake",
        )


class _FakePapers:
    def get_chunks(self, ids):
        return {}

    def get(self, pid):
        return None

    def list_elements(self, pid, limit=2000):
        return []


class _FakeDevlog:
    def __init__(self):
        self.records = []

    def record(self, name, **kwargs):
        self.records.append((name, kwargs))


class _FakeRetrieval:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    async def retrieve(self, query, paper_ids, top_k=None):
        self.calls.append(query)
        return self.outcome


def test_agentic_refine_rewrites_and_merges_evidence():
    container = SimpleNamespace(
        settings=SimpleNamespace(AGENTIC_SUFFICIENCY_ENABLED=True),
        llm=_FakeLLM(),
        devlog=_FakeDevlog(),
        papers=_FakePapers(),
    )
    service = GenerationService(container)  # type: ignore[arg-type]
    original = RetrievalOutcome(
        hits=[_hit("c1"), _hit("c2")], stages=[], query_used="原问题",
        feedback_terms=[],
    )
    retry = RetrievalOutcome(
        hits=[_hit("c2"), _hit("c3")], stages=[StageInfo(name="retry_stage", detail="ok")],
        query_used="ablation mIoU", feedback_terms=["miou"],
    )
    service.retrieval = _FakeRetrieval(retry)  # type: ignore[assignment]

    stages: list[StageInfo] = []
    rewritten, outcome, evidences, blocks = asyncio.run(
        service._agentic_refine(
            req=ChatRequest(question="mIoU 是多少"),
            rewritten="mIoU 是多少",
            outcome=original,
            evidences=[],
            blocks=["[E1] 原文"],
            budget=3200,
            top_k=6,
            stages=stages,
        )
    )

    assert rewritten == "ablation mIoU"
    assert service.retrieval.calls == ["ablation mIoU"]
    assert [h.chunk.chunk_id for h in outcome.hits] == ["c2", "c3", "c1"]
    assert len(evidences) == 3
    assert len(blocks) == 3
    assert any(s.name == "agentic_gate" and "证据不足" in s.detail for s in stages)
    assert any(s.name == "evidence_after_agentic" for s in stages)
    assert any(s.name == "retry_stage" for s in outcome.stages)
    assert container.devlog.records[0][0] == "agentic_gate"


def test_agentic_refine_skips_in_stub_mode():
    llm = _FakeLLM()
    llm.is_stub = True
    container = SimpleNamespace(
        settings=SimpleNamespace(AGENTIC_SUFFICIENCY_ENABLED=True),
        llm=llm,
        devlog=_FakeDevlog(),
        papers=_FakePapers(),
    )
    service = GenerationService(container)  # type: ignore[arg-type]
    original = RetrievalOutcome(hits=[_hit("c1")], stages=[], query_used="q", feedback_terms=[])
    service.retrieval = _FakeRetrieval(original)  # type: ignore[assignment]

    stages: list[StageInfo] = []
    rewritten, outcome, _, _ = asyncio.run(
        service._agentic_refine(
            req=ChatRequest(question="q"),
            rewritten="q",
            outcome=original,
            evidences=[],
            blocks=["[E1] x"],
            budget=3200,
            top_k=6,
            stages=stages,
        )
    )
    assert rewritten == "q"
    assert outcome is original
    assert service.retrieval.calls == []
    assert "跳过" in stages[0].detail
