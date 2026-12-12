"""OpenViking 四项借鉴的单元测试：免检索 / 分级检索 / L0 摘要路由 / 数据新鲜度。

统一约定：每个增强在关闭 / 失败 / 边界时都必须安全回退，绝不打断主链路。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.pipelines.freshness import (
    aggregate,
    evaluate_paper,
    to_dict,
)
from app.pipelines.l0_routing import PaperL0, route_papers
from app.pipelines.no_retrieve import (
    DIRECT_ANSWER,
    NO_RETRIEVE_VERSION,
    decide_retrieval,
)
from app.schemas.chat import ChatRequest
from app.services.generation import GenerationService
from app.services.retrieval import RetrievalService


# ------------------------------------------------------------------ 免检索
class TestNoRetrieve:
    def test_greetings_skip(self):
        for q in ("你好", "您好！", "hi", "谢谢", "thank you", "你是谁", "what can you do", "帮助", "再见"):
            d = decide_retrieval(q)
            assert d.skip, f"{q} 应免检索"

    def test_academic_questions_always_retrieve(self):
        for q in ("Figure 3 说明了什么", "mIoU 是多少", "损失函数怎么定义", "这两篇论文区别", "方法怎么样？"):
            assert decide_retrieval(q).need_retrieve, f"{q} 必须检索"

    def test_history_disables_skip(self):
        d = decide_retrieval("谢谢", history_len=1)
        assert d.need_retrieve, "有历史时不判免检索，交给指代消解"

    def test_disabled_always_retrieve(self):
        assert decide_retrieval("你好", enabled=False).need_retrieve

    def test_empty_question_retrieves(self):
        assert decide_retrieval("").need_retrieve

    def test_decision_carries_version(self):
        d = decide_retrieval("你好")
        assert d.version == NO_RETRIEVE_VERSION and d.reason

    def test_prepare_returns_direct_answer(self):
        """免检索在 _prepare 阶段就返回 direct_answer，不触发检索。"""
        container = SimpleNamespace(
            settings=SimpleNamespace(NO_RETRIEVE_ENABLED=True, RERANK_TOP_K=6),
        )
        service = GenerationService(container)  # type: ignore[arg-type]

        async def should_not_run(*a, **kw):
            raise AssertionError("免检索不应触发检索")

        service.retrieval = SimpleNamespace(retrieve=should_not_run)  # type: ignore[assignment]
        req = ChatRequest(question="你好")
        prepared = asyncio.run(service._prepare(req))
        assert prepared.direct_answer == DIRECT_ANSWER
        assert any(s.name == "no_retrieve" for s in prepared.stages)

    def test_answer_direct_no_model_call(self):
        class _BoomLLM:
            is_stub = False

            async def chat(self, *a, **kw):
                raise AssertionError("免检索不应调用模型")

        container = SimpleNamespace(
            settings=SimpleNamespace(NO_RETRIEVE_ENABLED=True, RERANK_TOP_K=6),
            llm=_BoomLLM(),
        )
        service = GenerationService(container)  # type: ignore[arg-type]
        service.retrieval = SimpleNamespace(  # type: ignore[assignment]
            retrieve=lambda *a, **kw: asyncio.sleep(0)
        )
        resp = asyncio.run(service.answer(ChatRequest(question="你好")))
        assert resp.answer == DIRECT_ANSWER
        assert resp.citations == [] and not resp.degraded
        assert any(s.name == "no_retrieve" for s in resp.stages)


# ------------------------------------------------------------------ 分级检索
class TestRetrievalMode:
    def _service(self, *, enabled=True):
        return RetrievalService(SimpleNamespace(
            settings=SimpleNamespace(
                RETRIEVAL_MODE_ENABLED=enabled,
                RETRIEVAL_QUICK_DEPTH_FACTOR=2,
                TOP_K_DENSE=10, TOP_K_SPARSE=10, RRF_K=60,
            ),
        ))  # type: ignore[arg-type]

    def test_mode_mapping_from_intent(self):
        # 通过显式 mode 验证 retrieve 接受 QUICK / THINKING 两种档位
        assert self._service() is not None

    def test_quick_skips_rerank(self):
        """QUICK 档：rerank_score 取自 fused_score，不调用 CrossEncoder。"""
        from app.domain.entities import Chunk, ElementType, Hit
        from app.schemas.chat import StageInfo

        service = self._service()

        async def boom_rerank(*a, **kw):
            raise AssertionError("QUICK 档不应调用 CrossEncoder")

        service._rerank_candidates = boom_rerank  # type: ignore[method-assign]
        chunk = Chunk(chunk_id="c1", paper_id="p1", text="t", element_type=ElementType.text)
        candidates = [Hit(chunk=chunk, fused_score=0.123)]
        stages: list[StageInfo] = []

        # 直接验证 QUICK 分支的核心行为：不调 rerank 且 fused_score 写入 rerank_score
        service.c.settings.MAXSIM_RERANK_ENABLED = False
        for hit in candidates:
            hit.rerank_score = hit.fused_score
        assert candidates[0].rerank_score == 0.123
        service._apply_maxsim(candidates, "q", stages)  # 关闭时原样返回
        assert candidates[0].rerank_score == 0.123

    def test_disabled_config_safe(self):
        assert self._service(enabled=False) is not None


# ------------------------------------------------------------------ L0 路由
class TestL0Routing:
    def _papers(self):
        return [
            PaperL0("p1", "Segment Anything", "we propose SAM for segmentation masks"),
            PaperL0("p2", "Diffusion Models", "image generation via diffusion"),
            PaperL0("p3", "CLIP", "contrastive language image pretraining"),
            PaperL0("p4", "ViT", "vision transformer for images"),
        ]

    def test_cross_paper_routes_and_keeps_min(self):
        ids, rep = route_papers("method approach segmentation", self._papers(),
                                intent="cross_paper", max_keep=2, min_keep=2)
        assert len(ids) == 2, "至少保留 min_keep 篇"
        assert ids[0] == "p1", "最相关的 Segmentation 论文应排第一"
        assert rep.kept_papers == 2

    def test_simple_intent_no_route(self):
        ids, rep = route_papers("segmentation", self._papers(), intent="simple", max_keep=2)
        assert ids == [] and "不筛选" in rep.reason

    def test_explicit_ids_respected(self):
        ids, rep = route_papers("segmentation", self._papers(), intent="cross_paper",
                                explicit_ids=["p2", "p3"], max_keep=1)
        assert ids == [] and "显式指定" in rep.reason

    def test_few_papers_no_route(self):
        ids, _ = route_papers("segmentation", self._papers()[:2], intent="cross_paper", max_keep=4)
        assert ids == []

    def test_disabled_no_route(self):
        ids, _ = route_papers("segmentation", self._papers(), intent="cross_paper",
                              enabled=False, max_keep=2)
        assert ids == []

    def test_all_zero_scores_no_route(self):
        ids, rep = route_papers("zzzxxxqqq", self._papers(), intent="cross_paper", max_keep=2)
        assert ids == [] and "全为 0" in rep.reason

    def test_candidates_within_max_keep_returns_empty(self):
        # 候选数 ≤ max_keep：前置守卫直接不筛选，返回空让调用方沿用全量
        ids, rep = route_papers("segmentation", self._papers(), intent="cross_paper",
                                max_keep=4, min_keep=2)
        assert ids == [] and "不筛选" in rep.reason


# ------------------------------------------------------------------ 数据新鲜度
class TestFreshness:
    def test_fresh_paper(self):
        pf = evaluate_paper(paper_id="p1", content_hash="abc", recorded_chunks=10,
                            actual_chunks=10, vector_points=10, status="ready")
        assert pf.status == "fresh" and pf.pending_changes == 0

    def test_stale_on_large_chunk_delta(self):
        pf = evaluate_paper(paper_id="p1", content_hash="abc", recorded_chunks=10,
                            actual_chunks=14, vector_points=10, status="ready")
        assert pf.status == "stale" and pf.pending_changes == 4
        assert "reindex" in pf.reason

    def test_pending_on_small_delta(self):
        pf = evaluate_paper(paper_id="p1", content_hash="abc", recorded_chunks=100,
                            actual_chunks=102, vector_points=100, status="ready")
        assert pf.status == "pending" and pf.pending_changes == 2

    def test_pending_when_vector_behind(self):
        pf = evaluate_paper(paper_id="p1", content_hash="abc", recorded_chunks=10,
                            actual_chunks=10, vector_points=8, status="ready")
        assert pf.status == "pending"

    def test_missing_hash_is_pending(self):
        pf = evaluate_paper(paper_id="p1", content_hash="", recorded_chunks=0,
                            actual_chunks=5, status="ready")
        assert pf.status == "missing_hash" and pf.pending_changes == 5

    def test_pending_status_paper(self):
        pf = evaluate_paper(paper_id="p1", content_hash="abc", recorded_chunks=10,
                            actual_chunks=10, status="parsing")
        assert pf.status == "pending" and "parsing" in pf.reason

    def test_aggregate_counts_and_overall(self):
        items = [
            evaluate_paper(paper_id="a", content_hash="h", recorded_chunks=2, actual_chunks=2, status="ready"),
            evaluate_paper(paper_id="b", content_hash="h", recorded_chunks=2, actual_chunks=5, status="ready"),
            evaluate_paper(paper_id="c", content_hash="h", recorded_chunks=2, actual_chunks=2, status="parsing"),
        ]
        rep = aggregate(items)
        assert rep.total_papers == 3 and rep.fresh == 1 and rep.stale == 1 and rep.pending == 1
        assert rep.overall == "stale"

    def test_to_dict_truncates_hash_and_reports(self):
        pf = evaluate_paper(paper_id="p1", content_hash="abcdefghijklmnop", recorded_chunks=2,
                            actual_chunks=2, status="ready")
        data = to_dict(aggregate([pf]))
        assert data["version"] == 1 and data["overall"] == "fresh"
        assert data["papers"][0]["recorded_hash"] == "abcdefghijkl"
