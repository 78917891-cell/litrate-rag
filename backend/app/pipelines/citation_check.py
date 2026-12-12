"""引用逐字校验：每条 Citation 的 snippet 必须真实出现在对应证据原文里。

借鉴 Typed Agentic RAG 的 exact quote check。当前 `parse_citations()` 用
evidence.text[:260] 生成 snippet，正常情况下必然通过；这一步是护栏：
将来若改成模型自报引用片段、或从旧缓存恢复引用，失效引用会被丢弃而不是
冒充有出处。纯函数、无模型调用、无外部依赖。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schemas.chat import Citation, Evidence

_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    """忽略空白差异与大小写：PDF 解析常把换行/空格插进同一个词。"""
    return _WS_RE.sub("", text or "").lower()


@dataclass
class CitationCheck:
    checked: int = 0
    kept: int = 0
    dropped: list[dict] = field(default_factory=list)

    def model_dump(self) -> dict:
        return {
            "checked": self.checked,
            "kept": self.kept,
            "dropped": list(self.dropped),
        }


def validate_citations(
    citations: list[Citation], evidences: list[Evidence]
) -> tuple[list[Citation], CitationCheck]:
    """丢弃无法在证据原文中逐字定位的引用；返回结果与审计报告。"""
    by_ref = {e.citation_ref: e for e in evidences}
    report = CitationCheck(checked=len(citations))
    kept: list[Citation] = []
    for cit in citations:
        ev = by_ref.get(cit.ref)
        if ev is None:
            report.dropped.append({"ref": cit.ref, "reason": "证据编号不存在"})
            continue
        snippet = (cit.snippet or "").strip()
        if snippet and _normalize(snippet) not in _normalize(ev.text):
            report.dropped.append({"ref": cit.ref, "reason": "引用片段不在证据原文中"})
            continue
        kept.append(cit)
    report.kept = len(kept)
    return kept, report


__all__ = ["CitationCheck", "validate_citations"]
