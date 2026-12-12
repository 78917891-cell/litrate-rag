"""引用逐字校验：失效引用必须被丢弃，不能冒充有出处。"""
from __future__ import annotations

from app.pipelines.citation_check import validate_citations
from app.schemas.chat import Citation, Evidence


def _evidence() -> Evidence:
    return Evidence(
        evidence_id="E1", citation_ref="[E1]", paper_id="p1",
        text="模型在语义分割任务上的 mIoU 为 45.2%，使用 Swin-B 作为骨干。",
    )


def _citation(snippet: str, ref: str = "[E1]") -> Citation:
    return Citation(ref=ref, paper_id="p1", snippet=snippet)


def test_valid_snippet_is_kept():
    kept, report = validate_citations([_citation("mIoU 为 45.2%")], [_evidence()])
    assert len(kept) == 1
    assert report.checked == 1 and report.kept == 1 and report.dropped == []


def test_snippet_with_whitespace_difference_still_matches():
    kept, _ = validate_citations([_citation("mIoU为 45.2%， 使用Swin-B")], [_evidence()])
    assert len(kept) == 1


def test_fabricated_snippet_is_dropped():
    kept, report = validate_citations([_citation("mIoU 为 99.9%")], [_evidence()])
    assert kept == []
    assert report.dropped[0]["reason"] == "引用片段不在证据原文中"


def test_citation_to_unknown_evidence_is_dropped():
    kept, report = validate_citations([_citation("证据原文", "[E99]")], [_evidence()])
    assert kept == []
    assert report.dropped[0]["reason"] == "证据编号不存在"


def test_empty_snippet_is_allowed_for_backward_compatibility():
    kept, _ = validate_citations([_citation("")], [_evidence()])
    assert len(kept) == 1
