"""主张—证据支持库（claim support bank）。

把一次回答的主张逐句对齐到证据与文献来源，生成可审计的行表：
  claim_id | sentence | status | cited_evidence | evidence_id | source_identity | source_ref | numbers_ok | snippet_ok

与 `claim_check` 的分工：
- `claim_check` 判「哪句没出处」，输出逐句 verdict；
- 本模块把 verdict 固化成**科研可复用的支持库行表**，并附来源身份去重与库自检——
  同一篇论文被多条主张反复引用时，唯一来源数不会被重复计数抬高。

规则版（`support-bank-lex-v1`），零模型、零联网、stub 降级可用：
- 复用 `claim_check.check_claims`，不另造支撑判定；
- 来源身份按 DOI / arXiv / PMID / BibTeX key / URL / 归一化标题稳定派生，
  避免只靠本地 Source ID 去重导致「换个标签就算一篇新文献」；
- `verify_support_bank` 检查结构完整性与引用悬空，错误阻断、警告只提示。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.pipelines.claim_check import (
    CLAIM_CHECK_VERSION,
    STATUS_SUPPORTED,
    check_claims,
)

SUPPORT_BANK_VERSION = "support-bank-lex-v1"

_ANCHOR_RE = re.compile(r"\[E?(\d{1,2})\]")
_DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+", re.I)
_ARXIV_RE = re.compile(
    r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)([a-z-]+/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?", re.I
)
_PMID_RE = re.compile(r"(?:pmid\s*:?\s*|pubmed\.ncbi\.nlm\.nih\.gov/)(\d+)", re.I)
_BIB_RE = re.compile(r"@\w+\s*\{\s*([^,\s]+)")
_URL_RE = re.compile(r"https?://[^\s|}]+")
_SENT_END_RE = re.compile(r"[.!?。！？]")
_REF_FORMAT_RE = re.compile(
    r"@|doi|http|arxiv|proceedings|journal|《|10\.\d{4,9}/", re.I
)
_WS_RE = re.compile(r"\s+")


def source_identity(reference: str) -> str:
    """返回稳定的来源身份；同一文献换标签不得抬高唯一来源数。"""
    text = (reference or "").strip()
    lowered = text.lower()
    doi = _DOI_RE.search(lowered)
    if doi:
        return f"doi:{doi.group(0).rstrip('.,;)}]')}"
    arxiv = _ARXIV_RE.search(lowered)
    if arxiv:
        return f"arxiv:{arxiv.group(1)}"
    pmid = _PMID_RE.search(lowered)
    if pmid:
        return f"pmid:{pmid.group(1)}"
    bib = _BIB_RE.search(text)
    if bib:
        return f"bib:{bib.group(1).strip().lower()}"
    url = _URL_RE.search(lowered)
    if url:
        return f"url:{url.group(0).rstrip('.,;)}]')}"
    normalized = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", lowered)).strip()
    return f"text:{normalized}" if normalized else "text:empty"


def _normalize_quote(text: str) -> str:
    return _WS_RE.sub("", text or "").lower()


def _extract_evidence_id(block: str, index: int) -> str:
    head = block.split("\n", 1)[0]
    hit = _ANCHOR_RE.search(head)
    return f"E{hit.group(1)}" if hit else f"E{index + 1}"


def _snippet_ok(citations: list[dict], by_id: dict[str, str]) -> dict[str, bool]:
    """校验每条引用的 snippet 是否逐字命中对应证据原文。"""
    result: dict[str, bool] = {}
    for cit in citations:
        ref = str(cit.get("ref") or "").strip()
        if not ref.startswith("E"):
            ref = f"E{ref}"
        if ref in result and result[ref] is False:
            continue
        snippet = (cit.get("snippet") or "").strip()
        if not snippet:
            continue
        result[ref] = _normalize_quote(snippet) in _normalize_quote(by_id.get(ref, ""))
    return result


def build_support_bank(
    answer: str,
    evidence_blocks: list[str],
    *,
    sources: dict[str, str] | None = None,
    citations: list[dict] | None = None,
) -> dict:
    """由答案与证据块自动生成主张—证据支持库。

    `sources` 可选：{"E1": "@inproceedings{vaswani2017, doi=10.48550/...}"}；
    未提供时从证据块首行（含《论文标题》/ DOI / arXiv 等）提取来源文本。
    `citations` 可选：[{"ref": "E1", "snippet": "..."}]，用于逐字校验。
    """
    blocks = list(evidence_blocks or [])
    by_id = {_extract_evidence_id(b, i): b for i, b in enumerate(blocks)}
    source_map = {str(k).lstrip("[").rstrip("]"): v for k, v in (sources or {}).items()}
    snippet_map = _snippet_ok(citations or [], by_id)
    report = check_claims(answer, blocks)

    rows: list[dict] = []
    for idx, verdict in enumerate(report.claims, start=1):
        ev_id = verdict.evidence_id or ""
        ref_text = source_map.get(ev_id) or by_id.get(ev_id, "")
        if not ref_text and blocks:
            ref_text = blocks[0]
        cite = verdict.cited_evidence or ""
        rows.append({
            "claim_id": f"C{idx:02d}",
            "sentence": verdict.text,
            "status": verdict.status,
            "cited_evidence": cite,
            "evidence_id": ev_id,
            "source_ref": ref_text.split("\n", 1)[0][:240],
            "source_identity": source_identity(ref_text),
            "numbers": list(verdict.numbers),
            "numbers_ok": verdict.numbers_ok,
            "citation_matched": verdict.citation_matched,
            "snippet_ok": snippet_map.get(ev_id),
        })

    identities = [r["source_identity"] for r in rows]
    unique_sources = len(set(identities))
    return {
        "version": SUPPORT_BANK_VERSION,
        "claim_check_version": CLAIM_CHECK_VERSION,
        "evidence_ids": sorted(by_id),
        "rows": rows,
        "stats": {
            "claims": len(rows),
            "supported": report.supported,
            "partial": report.partial,
            "unsupported": report.unsupported,
            "unverifiable": report.unverifiable,
            "coverage": report.coverage,
            "unique_sources": unique_sources,
            "duplicated_source_uses": len(identities) - unique_sources,
            "citation_mismatch": report.citation_mismatch,
            "numeric_mismatch": sum(1 for r in rows if r["numbers_ok"] is False),
            "snippet_mismatch": sum(1 for r in rows if r["snippet_ok"] is False),
        },
    }


@dataclass(frozen=True)
class SupportFinding:
    severity: str  # error / warning
    code: str
    detail: str
    row: int | None = None

    def to_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code,
                "detail": self.detail, "row": self.row}


_VALID_STATUS = {STATUS_SUPPORTED, "partial", "unsupported", "unverifiable"}


def verify_support_bank(bank: dict) -> list[SupportFinding]:
    """校验支持库结构、引用悬空与来源去重口径。"""
    findings: list[SupportFinding] = []
    if not isinstance(bank, dict):
        return [SupportFinding("error", "bank_type", "支持库必须是 JSON 对象")]
    if bank.get("version") != SUPPORT_BANK_VERSION:
        findings.append(SupportFinding("error", "version",
                                       f"版本应为 {SUPPORT_BANK_VERSION}，实际 {bank.get('version')!r}"))
    rows = bank.get("rows")
    if not isinstance(rows, list) or not rows:
        findings.append(SupportFinding("error", "empty_rows", "支持库没有主张行"))
        return findings
    known_ids = set(bank.get("evidence_ids") or [])
    identities: dict[str, int] = {}

    for idx, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            findings.append(SupportFinding("error", "row_type", "行必须是对象", idx))
            continue
        for key in ("claim_id", "sentence", "status", "source_identity", "source_ref"):
            if not str(row.get(key) or "").strip():
                findings.append(SupportFinding("error", "missing_field", f"缺少字段 {key}", idx))
        sentence = str(row.get("sentence") or "").strip()
        if len(sentence) < 8:
            findings.append(SupportFinding("error", "weak_claim", "主张句过短，不足以作为核查单元", idx))
        elif not _SENT_END_RE.search(sentence):
            findings.append(SupportFinding("error", "weak_claim", "主张句缺少句末标点", idx))
        if row.get("status") not in _VALID_STATUS:
            findings.append(SupportFinding("error", "bad_status", f"未知支撑档位 {row.get('status')!r}", idx))
        ref = str(row.get("source_ref") or "")
        if len(ref) < 8 or not _REF_FORMAT_RE.search(ref):
            findings.append(SupportFinding("error", "weak_reference", "来源列缺少可识别的文献格式（DOI/arXiv/BibTeX/标题）", idx))
        for key in ("cited_evidence", "evidence_id"):
            value = str(row.get(key) or "").strip()
            if value and known_ids and value not in known_ids:
                findings.append(SupportFinding("error", "dangling_evidence",
                                               f"{key}={value} 不在证据编号清单中", idx))
        identity = str(row.get("source_identity") or "")
        if identity:
            identities[identity] = identities.get(identity, 0) + 1
        if row.get("citation_matched") is False:
            findings.append(SupportFinding("warning", "citation_mismatch", "引用锚点与内容最佳匹配块不一致", idx))
        if row.get("numbers_ok") is False:
            findings.append(SupportFinding("warning", "numeric_mismatch", "句中数字未在证据中出现", idx))
        if row.get("snippet_ok") is False:
            findings.append(SupportFinding("warning", "snippet_mismatch", "引用片段未在证据原文中逐字命中", idx))
        if row.get("status") == "unsupported":
            findings.append(SupportFinding("warning", "unsupported_claim", "主张未获证据支撑", idx))

    repeated = sum(count - 1 for count in identities.values())
    if repeated:
        findings.append(SupportFinding("warning", "repeated_source_use",
                                       f"{repeated} 条主张复用同一文献；唯一来源数按身份去重，不重复计数"))
    return findings


def render_markdown(bank: dict, findings: list[SupportFinding] | None = None) -> str:
    """渲染支持库与自检报告为 Markdown。"""
    stats = bank.get("stats") or {}
    lines = [
        "# 主张—证据支持库",
        "",
        f"- 版本：`{bank.get('version', SUPPORT_BANK_VERSION)}`",
        f"- 主张数：{stats.get('claims', 0)}；支撑 {stats.get('supported', 0)} / 部分 {stats.get('partial', 0)} / "
        f"未支撑 {stats.get('unsupported', 0)} / 无从核查 {stats.get('unverifiable', 0)}",
        f"- 唯一来源：{stats.get('unique_sources', 0)}；复用 {stats.get('duplicated_source_uses', 0)}；"
        f"引用错配 {stats.get('citation_mismatch', 0)}；数值不符 {stats.get('numeric_mismatch', 0)}",
        "",
        "| Claim | Sentence | Status | [E*] | Evidence | Source Identity | Source Ref |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in bank.get("rows") or []:
        cells = [
            str(row.get("claim_id") or ""),
            str(row.get("sentence") or "").replace("|", "\\|"),
            str(row.get("status") or ""),
            str(row.get("cited_evidence") or ""),
            str(row.get("evidence_id") or ""),
            str(row.get("source_identity") or ""),
            str(row.get("source_ref") or "").replace("|", "\\|"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    if findings is not None:
        lines.extend(["", "## 自检发现", ""])
        if findings:
            lines.append("| Severity | Check | Row | Detail |")
            lines.append("| --- | --- | ---: | --- |")
            for f in findings:
                lines.append(f"| {f.severity} | `{f.code}` | {f.row or ''} | {f.detail.replace('|', chr(92) + '|')} |")
        else:
            lines.append("无发现。")
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "SUPPORT_BANK_VERSION", "SupportFinding", "build_support_bank",
    "render_markdown", "source_identity", "verify_support_bank",
]
