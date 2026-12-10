"""章节 / 附录锚点的检索侧契约测试。"""
from __future__ import annotations

from app.domain.entities import Chunk, ElementType
from app.services.retrieval import _anchor_surface, _boost_anchor, _detect_anchor


def test_detect_anchor_recognizes_sections_and_appendix():
    assert _detect_anchor("Sec.4.2 的结果是什么") == ("sec", "4.2")
    assert _detect_anchor("第 3 章讲了什么") == ("sec", "3")
    assert _detect_anchor("附录 B 的表格呢") == ("app", "b")
    assert _detect_anchor("Figure 3 说明了什么") == ("fig", "3")


def test_anchor_surface_includes_chinese_and_english_aliases():
    assert "section 4.2" in _anchor_surface("sec", "4.2")
    assert "第4.2节" in _anchor_surface("sec", "4.2")
    assert "appendix a" in _anchor_surface("app", "a")
    assert "附录a" in _anchor_surface("app", "a")


def _chunk(cid: str, section: str, anchors: list[str] | None = None) -> Chunk:
    return Chunk(
        chunk_id=cid,
        paper_id="p1",
        text="text",
        section_path=section,
        ref_anchors=anchors or [],
        element_type=ElementType.text,
    )


def test_boost_anchor_lifts_section_matching_chunk():
    fused = [("c1", 0.4), ("c2", 0.9)]
    cmap = {
        "c1": _chunk("c1", "4.2 Experiments"),
        "c2": _chunk("c2", "2.1 Method"),
    }
    out = _boost_anchor(fused, cmap, ("sec", "4.2"))
    scores = dict(out)
    assert abs(scores["c1"] - 0.65) < 1e-9  # 0.4 + 0.25 锚点加权
    assert abs(scores["c2"] - 0.9) < 1e-9


def test_boost_anchor_lifts_appendix_via_ref_anchor():
    fused = [("c1", 0.4), ("c2", 0.9)]
    cmap = {
        "c1": _chunk("c1", "Appendix A", ["appa"]),
        "c2": _chunk("c2", "2.1 Method"),
    }
    out = _boost_anchor(fused, cmap, ("app", "a"))
    scores = dict(out)
    assert abs(scores["c1"] - 0.65) < 1e-9  # ref_anchors 命中 appA
    assert abs(scores["c2"] - 0.9) < 1e-9


def test_boost_anchor_ignores_unrelated_number():
    fused = [("c1", 0.4), ("c2", 0.9)]
    cmap = {
        "c1": _chunk("c1", "4.2 Experiments"),
        "c2": _chunk("c2", "2.1 Method"),
    }
    out = _boost_anchor(fused, cmap, ("sec", "7.7"))
    assert [cid for cid, _ in out] == ["c2", "c1"]
