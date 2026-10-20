"""证据冲突检测：指标冲突 / 立场冲突 / 防误报。"""
from __future__ import annotations

from app.pipelines.conflict import (
    METRIC_RE,
    detect_conflicts,
    format_conflict_hint,
)
from app.schemas.chat import Evidence


def _ev(eid: str, paper_id: str, text: str, title: str = "", page: int = 3) -> Evidence:
    return Evidence(
        evidence_id=eid,
        citation_ref=f"[{eid}]",
        paper_id=paper_id,
        paper_title=title or f"论文{paper_id}",
        page=page,
        text=text,
    )


class TestMetricRegex:
    def test_basic_units(self):
        assert METRIC_RE.search("reaches 85.2% accuracy")
        assert METRIC_RE.search("78.1 mAP on COCO")
        assert METRIC_RE.search("0.83 IoU")

    def test_reverse_form(self):
        from app.pipelines.conflict import METRIC_REVERSE_RE

        assert METRIC_REVERSE_RE.search("an accuracy of 91.4")
        assert METRIC_REVERSE_RE.search("mAP is 78.1")
        # 分隔词不明确时不当指标处理
        assert METRIC_REVERSE_RE.search("accuracy on 3 datasets") is None

    def test_no_false_positive_inside_words(self):
        # heatmap 里的 "map"、according 里的 "acc" 不该被当成指标
        assert METRIC_RE.search("the heatmap is visualized") is None
        assert METRIC_RE.search("according to the paper") is None

    def test_percent_value_captured(self):
        m = METRIC_RE.search("achieves 91.4% top-1")
        assert m is not None
        assert m.group("val") == "91.4"
        assert m.group("unit") == "%"


class TestMetricConflict:
    def test_same_metric_different_papers_flags(self):
        evs = [
            _ev("E1", "p1", "Our model reaches 85.2 mAP on COCO.", title="论文A"),
            _ev("E2", "p2", "The baseline obtains 78.1 mAP on COCO.", title="论文B"),
        ]
        notes = detect_conflicts(evs)
        assert len(notes) == 1
        assert notes[0].kind == "metric"
        assert notes[0].topic.startswith("mAP")
        assert len(notes[0].papers) == 2

    def test_same_value_no_conflict(self):
        evs = [
            _ev("E1", "p1", "reaches 85.2 mAP on COCO."),
            _ev("E2", "p2", "obtains 85.2 mAP on COCO."),
        ]
        assert detect_conflicts(evs) == []

    def test_single_paper_no_conflict(self):
        evs = [_ev("E1", "p1", "85.2 mAP then 78.1 mAP elsewhere")]
        assert detect_conflicts(evs) == []

    def test_percent_forms_merge_into_one_conflict(self):
        # 两篇都带 % 时按百分比合并判定（是一条冲突，不是两条）
        evs = [
            _ev("E1", "p1", "reaches 91.4% accuracy on ImageNet."),
            _ev("E2", "p2", "reports 89.0% acc on ImageNet."),
        ]
        notes = detect_conflicts(evs)
        assert len(notes) == 1
        assert notes[0].topic.startswith("%")

    def test_acc_and_accuracy_normalized(self):
        # 不带 % 的反向写法：acc 与 accuracy 是同一个指标，应合并判定
        evs = [
            _ev("E1", "p1", "reaches an accuracy of 91.4 on ImageNet."),
            _ev("E2", "p2", "reports an acc of 89.0 on ImageNet."),
        ]
        notes = detect_conflicts(evs)
        assert len(notes) == 1
        assert notes[0].topic.startswith("accuracy")

    def test_conflict_ids_stable(self):
        evs = [
            _ev("E1", "p1", "85.2 mAP on COCO."),
            _ev("E2", "p2", "78.1 mAP on COCO."),
            _ev("E3", "p3", "0.83 F1 score here."),
            _ev("E4", "p4", "0.71 F1 score there."),
        ]
        notes = detect_conflicts(evs)
        assert [n.conflict_id for n in notes] == ["c1", "c2"]


class TestStanceConflict:
    def test_opposite_polarity_same_benchmark_flags(self):
        evs = [
            _ev("E1", "p1", "Our method outperforms prior work on COCO.", title="论文A"),
            _ev("E2", "p2", "It underperforms strong baselines on COCO.", title="论文B"),
        ]
        notes = detect_conflicts(evs)
        assert len(notes) == 1
        assert notes[0].kind == "stance"
        assert "COCO" in notes[0].topic.upper()

    def test_no_shared_benchmark_no_conflict(self):
        evs = [
            _ev("E1", "p1", "Our method outperforms prior work on ImageNet."),
            _ev("E2", "p2", "It underperforms baselines on Cityscapes."),
        ]
        assert detect_conflicts(evs) == []

    def test_same_paper_both_polarity_not_cross_conflict(self):
        evs = [
            _ev("E1", "p1", "outperforms on COCO but underperforms on KITTI."),
            _ev("E2", "p2", "a neutral description of the method."),
        ]
        assert detect_conflicts(evs) == []


class TestConflictHint:
    def test_hint_requires_explicit_statement(self):
        evs = [
            _ev("E1", "p1", "85.2 mAP on COCO."),
            _ev("E2", "p2", "78.1 mAP on COCO."),
        ]
        hint = format_conflict_hint(detect_conflicts(evs))
        assert "证据冲突提示" in hint
        assert "不得把不同结论融合成单一结论" in hint
        assert "85.2" in hint and "78.1" in hint

    def test_empty_hint_when_no_conflict(self):
        assert format_conflict_hint([]) == ""


class TestRobustness:
    def test_empty_evidence_list(self):
        assert detect_conflicts([]) == []

    def test_evidence_without_text(self):
        evs = [_ev("E1", "p1", ""), _ev("E2", "p2", "")]
        assert detect_conflicts(evs) == []
