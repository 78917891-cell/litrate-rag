"""回答阶段按问题动态选图的规则测试。"""
from __future__ import annotations

from app.schemas.chat import Evidence
from app.services.generation import _figure_relevance, _select_figures


def _fig(eid: str, no: str, text: str) -> Evidence:
    return Evidence(
        evidence_id=eid,
        citation_ref=f"[{eid}]",
        paper_id="p1",
        element_type="figure",
        figure_no=no,
        text=text,
        image_url=f"/assets/{eid}.png",
    )


def test_figure_number_hit_outweighs_generic_overlap():
    fig1 = _fig("E1", "1", "Figure 1: loss curve")
    fig3 = _fig("E3", "3", "Figure 3: mIoU comparison")
    question = "Figure 3 说明了什么"

    selected = _select_figures([fig1, fig3], question, cap=2)
    assert [e.evidence_id for e, _ in selected] == ["E3", "E1"]

    # 手工核算：tokenize 产出 11 个 token（figure/3 + 中文 unigram/bigram）；
    # E1 命中 figure（1/11），E3 命中 figure+3（2/11）再因图号命中 +1。
    assert abs(selected[0][1] - (1 + 2 / 11)) < 1e-9
    assert abs(selected[1][1] - 1 / 11) < 1e-9
    assert abs(_figure_relevance(question, fig3) - (1 + 2 / 11)) < 1e-9


def test_no_positive_match_falls_back_to_original_order():
    figs = [
        _fig("E1", "1", "loss curve"),
        _fig("E2", "2", "mIoU comparison"),
        _fig("E3", "3", "ablation study"),
    ]
    selected = _select_figures(figs, "天气如何", cap=2)
    assert [e.evidence_id for e, _ in selected] == ["E1", "E2"]
    assert all(score == 0.0 for _, score in selected)


def test_cap_limits_number_of_selected_figures():
    figs = [_fig(f"E{i}", str(i), "mIoU comparison") for i in range(1, 6)]
    selected = _select_figures(figs, "mIoU comparison", cap=3)
    assert len(selected) == 3
    assert all(score > 0 for _, score in selected)
