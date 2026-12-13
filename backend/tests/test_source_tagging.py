"""证据来源标记测试（借鉴 paper-qa 的 used_images）。

核心不变量：**插图只有真被 VLM 读过才算 `figure_image`**。这个区分存在的唯一目的，
就是不让界面上的缩略图把「只读了图注」的结论伪装成「看了图得出的结论」。
"""
from __future__ import annotations

from types import SimpleNamespace

from app.pipelines.source_tagging import (
    SOURCE_TAGGING_VERSION,
    source_kind_of,
    summary_line,
    tag_evidence_sources,
)
from app.schemas.chat import Evidence
from app.services.generation import GenerationService, parse_citations


def _ev(eid: str, *, element_type: str = "text", vlm_note: str = "", text: str = "证据原文") -> Evidence:
    return Evidence(
        evidence_id=eid,
        citation_ref=f"[{eid}]",
        paper_id="p1",
        paper_title="T",
        element_type=element_type,
        text=text,
        vlm_note=vlm_note,
        image_url="http://x/fig1.png" if element_type == "figure" else "",
    )


def _service(**overrides):
    settings = dict(EVIDENCE_SOURCE_TAGGING_ENABLED=True)
    settings.update(overrides)
    container = SimpleNamespace(
        settings=SimpleNamespace(**settings),
        llm=SimpleNamespace(is_stub=True),
        devlog=SimpleNamespace(record=lambda *a, **kw: None),
    )
    return GenerationService(container)  # type: ignore[arg-type]


# --------------------------------------------------------------- 单元：判定
def test_text_evidence_is_never_marked_as_using_images():
    assert source_kind_of(_ev("E1")) == "text"


def test_figure_without_vlm_note_is_caption_only():
    assert source_kind_of(_ev("E1", element_type="figure")) == "figure_caption"


def test_figure_with_vlm_note_counts_as_image_read():
    assert source_kind_of(_ev("E1", element_type="figure", vlm_note="图中显示三条曲线")) == "figure_image"


def test_blank_vlm_note_does_not_count_as_image_read():
    # VLM 调用返回空串也算没读：不能因为字段"存在"就当成看了图
    assert source_kind_of(_ev("E1", element_type="figure", vlm_note="   ")) == "figure_caption"


def test_table_and_formula_keep_their_own_kind():
    assert source_kind_of(_ev("E1", element_type="table")) == "table"
    assert source_kind_of(_ev("E2", element_type="formula")) == "formula"


def test_unknown_element_type_falls_back_to_text():
    assert source_kind_of(_ev("E1", element_type="chart")) == "text"


# --------------------------------------------------------------- 单元：批量打标
def test_tagging_fills_fields_and_counts():
    evidences = [
        _ev("E1"),
        _ev("E2", element_type="figure"),
        _ev("E3", element_type="figure", vlm_note="图中是一条折线"),
        _ev("E4", element_type="table"),
    ]
    report = tag_evidence_sources(evidences)
    assert [e.source_kind for e in evidences] == [
        "text", "figure_caption", "figure_image", "table",
    ]
    assert [e.used_images for e in evidences] == [False, False, True, False]
    assert report["counts"] == {"text": 1, "figure_caption": 1, "figure_image": 1, "table": 1}
    assert report["used_images"] == 1
    assert report["total"] == 4
    assert report["version"] == SOURCE_TAGGING_VERSION


def test_tagging_disabled_clears_stale_fields():
    # 同一个 Evidence 对象可能在反思重试里被复用，残留标签比没有标签更容易误导
    ev = _ev("E1", element_type="figure", vlm_note="图中有两条曲线")
    ev.source_kind = "figure_image"
    ev.used_images = True
    report = tag_evidence_sources([ev], enabled=False)
    assert ev.source_kind == "" and ev.used_images is False
    assert report["enabled"] is False
    assert summary_line(report) == "已关闭 → 不标记证据来源"


def test_summary_line_lists_only_present_kinds():
    report = tag_evidence_sources([_ev("E1"), _ev("E2", element_type="figure", vlm_note="看图")])
    line = summary_line(report)
    assert "标记 2 条" in line
    assert "正文 1" in line and "看图 1" in line
    assert "表格" not in line


def test_summary_line_handles_empty_evidence():
    report = tag_evidence_sources([])
    assert "无证据可标记" in summary_line(report)


# --------------------------------------------------------- 服务层与引用透传
def test_service_tags_sources_and_records_stage():
    from app.schemas.chat import StageInfo

    service = _service()
    evidences = [_ev("E1"), _ev("E2", element_type="figure", vlm_note="图中有网格")]
    stages: list[StageInfo] = []
    report = service._tag_sources(evidences, stages)
    assert report["used_images"] == 1
    assert stages[0].name == "source_tagging"
    assert "看图 1" in stages[0].detail


def test_citations_inherit_source_kind_from_evidence():
    evidences = [_ev("E1", text="正文证据"), _ev("E2", element_type="figure", vlm_note="图中有折线")]
    tag_evidence_sources(evidences)
    citations = parse_citations(evidences, "结论见 [E1] 与 [E2]。")
    assert [c.ref for c in citations] == ["[E1]", "[E2]"]
    assert [c.source_kind for c in citations] == ["text", "figure_image"]
    assert [c.used_images for c in citations] == [False, True]
