"""GitHub 标杆项目借鉴的三项优化之契约测试。

1. 上下文增强精排：_doc_of 把章节/论文/父块上下文喂给 CrossEncoder；
2. 多查询扩展：multi_query_views 生成互补视角 + _rrf_multi 按名次融合；
3. RAGAS 答案相关性：answer_relevancy 衡量答案是否覆盖问题要点。

期望值一律手工核算，不引用被测模块的常量，避免"自证式"断言。
"""
from __future__ import annotations

from types import SimpleNamespace

from app.domain.entities import Chunk, ElementType, Hit
from app.pipelines.query_plan import (
    INTENT_COMPLEX,
    INTENT_CROSS,
    INTENT_SIMPLE,
    multi_query_views,
)
from app.services.retrieval import RetrievalService, _rrf_multi


# ------------------------------------------------------------------ 1. 上下文增强精排
class _FakePapers:
    def __init__(self, titles: dict[str, str] | None = None):
        self._titles = titles or {}

    def get(self, pid: str):
        title = self._titles.get(pid)
        return SimpleNamespace(title=title) if title else None


def _svc(titles: dict[str, str] | None = None) -> RetrievalService:
    c = SimpleNamespace(papers=_FakePapers(titles))
    return RetrievalService(c)  # type: ignore[arg-type]


def _hit(text: str = "它提升了 3.2%", section: str = "4.2 实验", parent: str = "pid-parent") -> Hit:
    chunk = Chunk(
        chunk_id="c1", paper_id="p1", text=text,
        section_path=section, parent_chunk_id=parent,
        element_type=ElementType.text,
    )
    return Hit(chunk=chunk)


def test_doc_of_includes_section_paper_and_parent():
    svc = _svc({"p1": "多尺度特征融合"})
    parent = Chunk(chunk_id="pid-parent", paper_id="p1", text="本文在 COCO 上评估了多尺度方法的精度")
    doc = svc._doc_of(_hit(), parent_map={"pid-parent": parent})

    assert "多尺度特征融合" in doc       # 论文标题
    assert "4.2 实验" in doc               # 章节路径
    assert "COCO" in doc                   # 父块上下文首句
    assert "它提升了 3.2%" in doc          # 原文仍在


def test_doc_of_without_context_degrades_gracefully():
    hit = _hit(section="", parent="")
    doc = _svc()._doc_of(hit)
    assert "它提升了 3.2%" in doc
    assert "None" not in doc
    assert doc.startswith("[text]")


# ------------------------------------------------------------------ 2. 多查询扩展
def test_multi_query_simple_returns_no_extra_views():
    assert multi_query_views("这篇文章讲了什么", INTENT_SIMPLE) == []


def test_multi_query_complex_generates_focused_views():
    views = multi_query_views("这个方法的实验效果如何？", INTENT_COMPLEX)
    assert len(views) >= 1
    assert any("experiment" in v or "metric" in v for v in views)
    assert all("这个方法的实验效果如何" in v for v in views)  # 原问题保留在每个视角里


def test_multi_query_caps_at_two_views():
    q = "这个方法的损失函数和实验指标以及创新点和局限性都分别是什么"
    assert len(multi_query_views(q, INTENT_CROSS)) <= 2


def test_rrf_multi_rewards_multi_view_consensus():
    # a 出现在三路、b 只在一路：手工核算 a 的 RRF 分数应更高
    r1 = [("a", 0.9), ("b", 0.5)]
    r2 = [("a", 0.8), ("c", 0.4)]
    r3 = [("a", 0.7), ("d", 0.3)]
    fused = dict(_rrf_multi([r1, r2, r3], k=60))
    expected_a = (1 / 61) * 3          # 三路都是第 1 名
    expected_b = 1 / 62                 # 仅一路第 2 名
    assert abs(fused["a"] - expected_a) < 1e-9
    assert abs(fused["b"] - expected_b) < 1e-9
    assert fused["a"] > fused["b"]


def test_rrf_multi_ignores_raw_scores():
    # 名次相同则分数相同，与原始 score 数值无关
    f1 = dict(_rrf_multi([[("x", 100.0), ("y", 1.0)]], k=60))
    f2 = dict(_rrf_multi([[("x", 0.1), ("y", 0.01)]], k=60))
    assert f1 == f2
