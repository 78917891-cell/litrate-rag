"""对比模块：统一维度正则抽取、来源标记、指标差值、CSV 导出。"""
from __future__ import annotations

from app.schemas.chat import CompareResponse
from app.services.comparison import METRIC_RE, ComparisonService


def test_extract_fields_backbone_and_params():
    text = (
        "We build on Swin-B with 88.0M parameters. Trained at 512×512 with AdamW, "
        "memory 201.5G FLOPs. mIoU reaches 48.7 on ADE20K."
    )
    fields = ComparisonService._extract_fields(text)
    assert fields.get("backbone") == "Swin-B"
    assert "88.0" in fields.get("params", "")
    assert "512×512" == fields.get("resolution")
    assert "AdamW" in fields.get("train_strategy", "")


def test_extract_fields_empty_when_absent():
    fields = ComparisonService._extract_fields("This paper proposes a new method.")
    assert fields == {}


def test_source_of_marks_regex_dims_as_original():
    assert ComparisonService._source_of("参数量", "88.0M", degraded=True) == "原文"
    assert ComparisonService._source_of("骨干网络", "Swin-B", degraded=False) == "原文"


def test_source_of_metric_inferred_in_llm_mode():
    assert ComparisonService._source_of("主要指标", "mIoU 48.7", degraded=False) == "推算"


def test_metric_notes_ranks_and_deltas():
    from app.schemas.chat import PaperCard

    cards = [
        PaperCard(paper_id="a", title="PaperA", metrics="mIoU 48.7, AP 42.5"),
        PaperCard(paper_id="b", title="PaperB", metrics="mIoU 45.2, AP 41.3"),
    ]
    notes = ComparisonService._metric_notes(cards)
    assert any("mIoU" in n and "PaperA" in n for n in notes)
    assert any("高" in n and "%" in n for n in notes)  # 差值百分比已计算


def test_metric_regex_does_not_cross_commas():
    """回归：指标名与数值之间不能跨过逗号错配。

    早期用 `[^0-9]{0,12}` 会把 "mIoU 48.7, AP 42.5" 里的逗号吃进去，
    把 AP 错配成 48.7，导致所有差值都算成 0%。
    """
    found = dict(METRIC_RE.findall("mIoU 48.7, AP 42.5"))
    assert found["mIoU"] == "48.7"
    assert found["AP"] == "42.5"


def test_metric_notes_reports_tie_not_zero_lead():
    """数值相同必须说成并列，不能说成"高 0.0%"（把平局写成领先）。"""
    from app.schemas.chat import PaperCard

    cards = [
        PaperCard(paper_id="a", title="PaperA", metrics="mIoU 45.2"),
        PaperCard(paper_id="b", title="PaperB", metrics="mIoU 45.2"),
    ]
    notes = ComparisonService._metric_notes(cards)
    assert len(notes) == 1
    assert "并列" in notes[0]
    assert "0.0%" not in notes[0]


def test_to_csv_roundtrip():
    resp = CompareResponse(
        columns=["对比维度", "PaperA", "PaperB"],
        rows=[
            {"对比维度": "核心创新点", "PaperA": "适配器", "PaperB": "解码器"},
            {"对比维度": "参数量", "PaperA": "88.0M", "PaperB": "90.1M"},
        ],
    )
    csv_text = ComparisonService.to_csv(resp)
    lines = csv_text.strip().splitlines()
    assert lines[0] == "对比维度,PaperA,PaperB"
    assert "适配器" in lines[1]
    assert "88.0M" in lines[2]
