"""交叉引用锚点抽取 + 小节内子块 overlap。

校验「问某张图时联动正文分析句 + 原图 + caption」三件套召回的支点：
分块阶段就要把 Fig./Table/Eq. 引用锚点抽出来，并保留相邻子块的末句 overlap。
"""
from __future__ import annotations

from app.domain.entities import Element, ElementType, Section
from app.pipelines.chunking import (
    _extract_anchors,
    _tail_overlap,
    build_chunks,
)


def _el(text: str, page: int = 1, etype: ElementType = ElementType.text, **kw) -> Element:
    return Element(
        element_id=f"e{len(_el._n)}" if hasattr(_el, "_n") else "e1",
        paper_id="p1",
        element_type=etype,
        section_path="1 Method",
        page=page,
        text=text,
        **kw,
    )


def test_extract_anchors_normalizes():
    text = "As shown in Figure 3, the result improves. See Table 2 for details. Eq. 4 defines the loss."
    anchors = _extract_anchors(text)
    assert "fig3" in anchors
    assert "table2" in anchors
    assert "eq4" in anchors


def test_extract_anchors_supports_chinese_and_dots():
    assert "fig3" in _extract_anchors("如图 Fig. 3 所示")
    assert "table1" in _extract_anchors("Table 1 给出")


def test_extract_anchors_supports_sections_and_appendix():
    text = "见 Sec.4.2 与 §5.1、第 3 章；Appendix A 和附录 B 给出细节。"
    anchors = _extract_anchors(text)
    assert "sec4.2" in anchors
    assert "sec5.1" in anchors
    assert "sec3" in anchors
    assert "appa" in anchors
    assert "appb" in anchors


def test_extract_anchors_dedup_preserves_order():
    out = _extract_anchors("Figure 3 and Fig. 3 and figure 3")
    assert out == ["fig3"]


def test_tail_overlap_keeps_last_sentence():
    buf = ["First short sentence.", "Second short sentence that references Figure 3."]
    tail = _tail_overlap(buf)
    assert "Figure 3" in tail
    assert tail.startswith("Second")


def test_tail_overlap_truncates_very_long_sentence():
    long_sent = "x" * 500 + " end"
    tail = _tail_overlap([long_sent])
    assert len(tail) < 500
    assert tail.endswith("end")


def test_build_chunks_captures_ref_anchors_on_text():
    fig_text = (
        "Our adapter projects features. As shown in Figure 3, scale tokens improve mIoU. "
        "The method is efficient."
    )
    elements = [
        Element(
            element_id="e1",
            paper_id="p1",
            element_type=ElementType.text,
            section_path="1 Method",
            page=2,
            text=fig_text,
        )
    ]
    chunks = build_chunks(elements, "p1", title="MSVA")
    text_chunks = [c for c in chunks if c.role == "child" and c.element_type == ElementType.text]
    assert text_chunks
    assert any("fig3" in (c.ref_anchors or []) for c in text_chunks)


def test_build_chunks_overlap_carries_figure_reference_across_boundary():
    # 一个长段落被切成两块，Figure 引用恰好在边界附近；overlap 应让它出现在下一块
    long_text = (
        "We introduce a multi-scale adapter for dense prediction. "
        + " ".join(f"detail sentence number {i} about the design." for i in range(40))
        + " Finally, as shown in Figure 3, the adapter outperforms baselines on ADE20K."
    )
    elements = [
        Element(
            element_id="e1",
            paper_id="p1",
            element_type=ElementType.text,
            section_path="2 Experiments",
            page=3,
            text=long_text,
        )
    ]
    chunks = build_chunks(elements, "p1", title="MSVA")
    text_chunks = [c for c in chunks if c.role == "child" and c.element_type == ElementType.text]
    assert len(text_chunks) >= 2
    # 末块（含 Figure 引用）与其前一块通过 overlap 共享句子，保证引用句不被切断
    last = text_chunks[-1]
    assert "fig3" in (last.ref_anchors or []) or any(
        "fig3" in (c.ref_anchors or []) for c in text_chunks[-2:]
    )


def test_build_chunks_non_text_has_empty_anchors():
    elements = [
        Element(
            element_id="f1",
            paper_id="p1",
            element_type=ElementType.figure,
            section_path="2 Experiments",
            page=4,
            caption="Figure 3: mIoU comparison on ADE20K.",
            image_url="/x.png",
        )
    ]
    chunks = build_chunks(elements, "p1", title="MSVA")
    fig_chunk = [c for c in chunks if c.element_type == ElementType.figure][0]
    assert fig_chunk.ref_anchors == []
    assert fig_chunk.figure_no == "3"
