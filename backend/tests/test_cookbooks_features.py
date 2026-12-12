"""rag-cookbooks 四项借鉴的单元测试：HyDE / 忠实度自检 / 句子级压缩 / 答案层反思。

统一约定：每个增强信号在 stub / 关闭 / 失败时都必须安全跳过，绝不打断主链路。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.adapters.llm import LLMResult
from app.pipelines.context_compression import (
    CONTEXT_COMPRESS_VERSION,
    compress_block,
    compress_blocks,
)
from app.pipelines.faithfulness import (
    build_faithfulness_messages,
    parse_faithfulness,
    to_report as faithfulness_report,
)
from app.pipelines.hyde import (
    HYDE_PROMPT_VERSION,
    build_hyde_messages,
    parse_hyde,
)
from app.pipelines.reflexion import (
    ReflexionVerdict,
    build_reflexion_messages,
    parse_reflexion,
    to_report as reflexion_report,
)
from app.schemas.chat import StageInfo
from app.services.generation import GenerationService
from app.services.retrieval import RetrievalService


# ------------------------------------------------------------------ HyDE
class TestHyDE:
    def test_messages_carry_question(self):
        msgs = build_hyde_messages("这个方法的 mIoU 是多少？")
        assert "mIoU" in msgs[1].parts[0].text
        assert msgs[0].role == "system"

    def test_parse_strips_fence_and_quotes(self):
        text = '```text\n"A hypothetical paper passage about segmentation adapters."\n```'
        assert parse_hyde(text) == "A hypothetical paper passage about segmentation adapters."

    def test_parse_empty_is_empty(self):
        assert parse_hyde("") == ""
        assert parse_hyde("```json\n{}\n```") == "{}"

    def test_stub_skips_hyde_recall(self):
        class _LLM:
            is_stub = True

            async def chat(self, *a, **kw):
                raise AssertionError("stub 模式不应调用 LLM")

        c = SimpleNamespace(
            settings=SimpleNamespace(HYDE_ENABLED=True),
            llm=_LLM(),
        )
        service = RetrievalService(c)  # type: ignore[arg-type]
        stages: list[StageInfo] = []
        hits, doc = asyncio.run(service._hyde_dense_recall("问题", None, stages))
        assert hits == [] and doc == ""
        assert any(s.name == "hyde_recall" and "跳过" in s.detail for s in stages)

    def test_hyde_generates_and_recalls(self):
        class _LLM:
            is_stub = False
            model = "fake"

            async def chat(self, messages, **kwargs):
                return LLMResult(text="We propose an adapter for semantic segmentation.", provider="fake", model="fake")

        class _Devlog:
            def record(self, *a, **kw):
                pass

        class _Embedder:
            async def embed_one(self, text):
                return [0.1, 0.2]

        class _Vector:
            def search(self, vec, top_k, paper_ids):
                return [("c1", 0.9)]

        c = SimpleNamespace(
            settings=SimpleNamespace(HYDE_ENABLED=True, TOP_K_DENSE=30),
            llm=_LLM(),
            devlog=_Devlog(),
            embedder=_Embedder(),
            vector=_Vector(),
        )
        service = RetrievalService(c)  # type: ignore[arg-type]
        stages: list[StageInfo] = []
        hits, doc = asyncio.run(service._hyde_dense_recall("分割方法", None, stages))
        assert hits == [("c1", 0.9)]
        assert "adapter" in doc.lower()
        assert any(s.name == "hyde_recall" and HYDE_PROMPT_VERSION in s.detail for s in stages)

    def test_hyde_failure_falls_back(self):
        class _LLM:
            is_stub = False

            async def chat(self, *a, **kw):
                raise RuntimeError("api down")

        c = SimpleNamespace(settings=SimpleNamespace(HYDE_ENABLED=True), llm=_LLM())
        service = RetrievalService(c)  # type: ignore[arg-type]
        stages: list[StageInfo] = []
        hits, doc = asyncio.run(service._hyde_dense_recall("问题", None, stages))
        assert hits == [] and doc == ""
        assert any("回退原检索" in s.detail for s in stages)


# ------------------------------------------------------------------ 忠实度
class TestFaithfulness:
    def test_parse_true_false_unknown(self):
        assert parse_faithfulness('{"grounded": true, "relevant": true}').ok is True
        assert parse_faithfulness('{"grounded": false, "relevant": true}').ok is False
        assert parse_faithfulness('{"grounded": true, "relevant": null}').ok is None
        assert parse_faithfulness("乱输出").ok is None

    def test_parse_accepts_fence_and_chinese(self):
        v = parse_faithfulness('```json\n{"grounded":"否","relevant":"是"}\n```')
        assert v.grounded is False and v.relevant is True

    def test_report_carries_version(self):
        report = faithfulness_report(parse_faithfulness('{"grounded":true,"relevant":true}'))
        assert report["prompt_version"] == "faithfulness-v1"
        assert report["ok"] is True

    def test_messages_carry_answer_and_evidence(self):
        msgs = build_faithfulness_messages("问题", "答案含 [E1]", ["[E1] 原文"])
        body = msgs[1].parts[0].text
        assert "问题" in body and "答案含 [E1]" in body and "[E1] 原文" in body

    def test_check_skips_in_stub(self):
        llm = SimpleNamespace(is_stub=True)
        container = SimpleNamespace(
            settings=SimpleNamespace(FAITHFULNESS_CHECK_ENABLED=True),
            llm=llm,
            devlog=SimpleNamespace(record=lambda *a, **kw: None),
        )
        service = GenerationService(container)  # type: ignore[arg-type]
        prepared = SimpleNamespace(refused=False, blocks=["[E1] 原文"])
        stages: list[StageInfo] = []
        report = asyncio.run(
            service._check_faithfulness(
                SimpleNamespace(question="问题"), "答案", prepared, stages  # type: ignore[arg-type]
            )
        )
        assert report["ok"] is None
        assert any(s.name == "faithfulness_check" and "跳过" in s.detail for s in stages)

    def test_check_runs_and_records(self):
        class _LLM:
            is_stub = False

            async def chat(self, *a, **kw):
                return LLMResult(
                    text='{"grounded":false,"relevant":true,"reason":"数字无出处"}',
                    provider="fake", model="fake",
                )

        container = SimpleNamespace(
            settings=SimpleNamespace(FAITHFULNESS_CHECK_ENABLED=True),
            llm=_LLM(),
            devlog=SimpleNamespace(record=lambda *a, **kw: None),
        )
        service = GenerationService(container)  # type: ignore[arg-type]
        prepared = SimpleNamespace(refused=False, blocks=["[E1] 原文"])
        stages: list[StageInfo] = []
        report = asyncio.run(
            service._check_faithfulness(
                SimpleNamespace(question="问题"), "答案是 99", prepared, stages  # type: ignore[arg-type]
            )
        )
        assert report["grounded"] is False and report["ok"] is False
        assert any(s.name == "faithfulness_check" and "grounded=False" in s.detail for s in stages)


# ------------------------------------------------------------------ 句子级压缩
class TestContextCompression:
    def test_short_block_unchanged(self):
        block = "[E1] 来源：论文\n一句短证据。"
        new, changed, kept = compress_block(block, "关键词", max_sentences=6)
        assert new == block and changed is False and kept == 1

    def test_compress_keeps_header_and_relevant_sentence(self):
        body = "。".join([
            "无关句子甲",
            "无关句子乙",
            "无关句子丙",
            "mIoU 指标达到 45.2",
            "无关句子丁",
            "无关句子戊",
        ]) + "。"
        block = f"[E1] 来源：论文\n{body}"
        new, changed, kept = compress_block(block, "mIoU 指标", max_sentences=3)
        assert changed is True
        assert new.startswith("[E1] 来源：论文")
        assert "mIoU 指标达到 45.2" in new
        assert kept == 3

    def test_structured_block_skipped(self):
        block = "[E1] 来源：论文\n<table><tr><td>x</td></tr></table>"
        new, changed, _ = compress_block(block, "x", max_sentences=1)
        assert new == block and changed is False

    def test_anchor_bonus_keeps_figure_sentence(self):
        body = "。".join([f"无第{i}句" for i in range(6)] + ["Figure 3 显示了结果"]) + "。"
        block = f"[E1] 来源：论文\n{body}"
        new, _, _ = compress_block(block, "Figure 3", max_sentences=2)
        assert "Figure 3 显示了结果" in new

    def test_compress_blocks_disabled_passthrough(self):
        blocks = ["[E1]\n" + "。".join(f"句{i}" for i in range(10))]
        new, report = compress_blocks(blocks, "查询", enabled=False)
        assert new == blocks and report["compressed"] == 0

    def test_report_version(self):
        blocks = ["[E1]\n" + "。".join(f"句{i}" for i in range(10))]
        _, report = compress_blocks(blocks, "查询")
        assert report["version"] == CONTEXT_COMPRESS_VERSION
        assert report["compressed"] == 1


# ------------------------------------------------------------------ 答案层反思
class TestReflexion:
    def test_verdict_should_retry(self):
        assert ReflexionVerdict(sufficient=False, missing=("mIoU",)).should_retry is True
        assert ReflexionVerdict(sufficient=False).should_retry is False
        assert ReflexionVerdict(sufficient=True, missing=("x",)).should_retry is False

    def test_parse_caps_missing_and_skip_on_failure(self):
        v = parse_reflexion(
            '{"sufficient":false,"missing":["a","b","c","d","e"]}'
        )
        assert len(v.missing) == 3
        assert parse_reflexion("乱输出").sufficient is True

    def test_sufficient_clears_missing(self):
        v = parse_reflexion('{"sufficient":true,"missing":["a"]}')
        assert v.missing == ()

    def test_report_carries_retried(self):
        report = reflexion_report(ReflexionVerdict(sufficient=False, missing=("x",)), retried=True)
        assert report["prompt_version"] == "reflexion-v1"
        assert report["retried"] is True

    def test_messages_carry_answer(self):
        msgs = build_reflexion_messages("问题", "答案", ["[E1] 原文"])
        body = msgs[1].parts[0].text
        assert "问题" in body and "答案" in body and "[E1] 原文" in body

    def test_generate_final_retries_once_on_insufficient(self):
        """答案不充分 → 带缺失要点二次检索重生成，严格限 1 轮。"""
        from app.schemas.chat import Evidence

        call_count = {"gen": 0, "retrieve": 0}

        class _LLM:
            is_stub = False
            name = "fake"
            model = "fake"

            async def chat(self, messages, **kwargs):
                call_count["gen"] += 1
                if kwargs.get("json_mode"):
                    # 反思判定：不充分
                    return LLMResult(
                        text='{"sufficient":false,"missing":["mIoU"],"reason":"缺指标"}',
                        provider="fake", model="fake",
                    )
                return LLMResult(text=f"答案版本{call_count['gen']}", provider="fake", model="fake")

        class _Devlog:
            def record(self, *a, **kw):
                pass

        c = SimpleNamespace(
            settings=SimpleNamespace(
                REFLEXION_ENABLED=True,
                FAITHFULNESS_CHECK_ENABLED=False,
                EVIDENCE_TOKEN_BUDGET=3200,
            ),
            llm=_LLM(),
            devlog=_Devlog(),
        )
        service = GenerationService(c)  # type: ignore[arg-type]

        async def fake_retrieve(*a, **kw):
            call_count["retrieve"] += 1
            return SimpleNamespace(hits=["hit"], stages=[], expanded_query="", expand_terms=[])

        service.retrieval = SimpleNamespace(retrieve=fake_retrieve)  # type: ignore[assignment]
        service._build_evidences = lambda hits: [  # type: ignore[method-assign]
            Evidence(evidence_id="E1", citation_ref="[E1]", paper_id="p1", text="原文")
        ]
        service._compress_context = lambda blocks, q, stages: blocks  # type: ignore[method-assign]
        service._evidence_block = lambda i, e: "[E1] 原文"  # type: ignore[method-assign]
        service._build_trace = lambda *a, **kw: None  # type: ignore[method-assign]

        prepared = SimpleNamespace(
            question="问题", rewritten="问题",
            evidences=[], blocks=["[E1] 原文"], stages=[], messages=[],
            refused=False, grading={}, trace=None, conflicts=[],
        )
        req = SimpleNamespace(question="问题", paper_ids=[], preset="", session_id="")
        text, faith, reflex, _ = asyncio.run(service._generate_final(req, prepared, 6))  # type: ignore[arg-type]
        assert call_count["retrieve"] == 1, "只重试 1 轮"
        assert reflex["retried"] is True
        assert reflex["missing"] == ["mIoU"]

    def test_generate_final_skips_reflexion_when_disabled(self):
        class _LLM:
            is_stub = False
            name = "fake"
            model = "fake"

            @property
            def is_stub(self):  # noqa: A003
                return False

            async def chat(self, messages, **kwargs):
                return LLMResult(text="答案", provider="fake", model="fake")

        c = SimpleNamespace(
            settings=SimpleNamespace(REFLEXION_ENABLED=False, FAITHFULNESS_CHECK_ENABLED=False),
            llm=_LLM(),
            devlog=SimpleNamespace(record=lambda *a, **kw: None),
        )
        service = GenerationService(c)  # type: ignore[arg-type]
        prepared = SimpleNamespace(
            question="问题", rewritten="问题", evidences=[], blocks=["[E1]"],
            stages=[], messages=[], refused=False, grading={}, trace=None, conflicts=[],
        )
        req = SimpleNamespace(question="问题", paper_ids=[], preset="", session_id="")
        text, faith, reflex, _ = asyncio.run(service._generate_final(req, prepared, 6))  # type: ignore[arg-type]
        assert text == "答案"
        assert reflex == {}
        assert any(s.name == "reflexion" and "跳过" not in s.detail for s in prepared.stages) is False
        assert any(s.name == "reflexion" for s in prepared.stages)
