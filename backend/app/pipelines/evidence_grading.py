"""逐条证据相关性分级（借鉴 Corrective RAG / Typed Agentic RAG）。

与 `agentic.py` 的分工：
- agentic.py 判断「整体证据够不够」，不够就改写查询再召回一次；
- 本模块判断「每一条证据该不该留给生成」，剔除跑题证据，全部剔除就拒答。

这是独立 Prompt 版本 `grading-v1`，答案生成 Prompt 仍是 v1.3。
模型不可用 / 输出不合法时全部按 relevant 处理，绝不会因为审查失败而丢证据。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.adapters.llm import ChatMessage, TextPart

GRADING_PROMPT_VERSION = "grading-v1"

SYSTEM_EVIDENCE_GRADING = """你是学术论文 RAG 系统的证据筛选员。

对每条 [E*] 证据，只判断它是否与用户问题直接相关，按三档输出：
- relevant：直接回答问题的要点，含所需方法、数值、图表结论或明确出处；
- ambiguous：沾边但缺关键细节，保留供参考，不能单独作为答案依据；
- irrelevant：跑题、只命中无关词、或重复信息，应剔除。

规则：
1. 只依据证据原文与问题字面，不补充论文之外的知识。
2. 不要回答问题，不要改写问题，不要评价证据真假。
3. 拿不准就标 ambiguous，不要轻易标 irrelevant。

输出严格 JSON（不要 Markdown 代码块、不要解释）：
{"grades": [{"ref": "E1", "label": "relevant", "reason": "一句话"}, ...]}"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)
_GRADE_RE = re.compile(r"(E\d+)\s*[:：]?\s*(relevant|irrelevant|ambiguous)", re.I)

_RELEVANT = "relevant"
_IRRELEVANT = "irrelevant"
_AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class EvidenceGrade:
    ref: str
    label: str = _RELEVANT
    reason: str = ""


def build_grading_messages(question: str, blocks: list[str]) -> list[ChatMessage]:
    body = "\n\n".join(blocks)[:6000]
    user = f"【用户问题】\n{question}\n\n【证据】\n{body}\n\n【逐条分级 JSON】"
    return [ChatMessage.system(SYSTEM_EVIDENCE_GRADING), ChatMessage.user(TextPart(user))]


def _normalize_label(value: object) -> str:
    text = str(value or "").strip().lower()
    if "irrelevant" in text or "不相关" in text or "无关" in text:
        return _IRRELEVANT
    if "ambiguous" in text or "模糊" in text or "不确定" in text or "沾边" in text:
        return _AMBIGUOUS
    return _RELEVANT


def parse_grading(text: str, expected_refs: list[str]) -> dict[str, EvidenceGrade]:
    """解析分级结果。

    保守原则：没给出的 ref 一律 relevant；未知 ref 忽略；解析失败返回空字典，
    由调用方按「全部保留」处理。宁可少筛，不可误删证据。
    """
    grades: dict[str, EvidenceGrade] = {}
    expected = {r.strip().upper() for r in expected_refs if r.strip()}
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    if not raw:
        return grades

    parsed: object = None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        for m in _GRADE_RE.finditer(raw):
            ref = m.group(1).upper()
            if ref in expected:
                grades[ref] = EvidenceGrade(ref, m.group(2).lower())
        return grades

    items = []
    if isinstance(parsed, dict):
        candidate = parsed.get("grades")
        if isinstance(candidate, list):
            items = candidate
    elif isinstance(parsed, list):
        items = parsed
    for item in items:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("ref") or item.get("ref_id") or "").strip().upper()
        if not ref or ref not in expected or ref in grades:
            continue
        grades[ref] = EvidenceGrade(
            ref=ref,
            label=_normalize_label(str(item.get("label") or item.get("grade") or "")),
            reason=str(item.get("reason") or "")[:200],
        )
    return grades


def filter_irrelevant(
    refs: list[str], grades: dict[str, EvidenceGrade]
) -> tuple[list[str], dict]:
    """按 [E*] 引用顺序过滤；返回保留的 ref 与可写进 trace 的报告。

    缺失的分级结果按 relevant 保留；ambiguous 保留但在报告里计数，
    只有明确 irrelevant 才剔除。
    """
    kept: list[str] = []
    dropped: list[str] = []
    for ref in refs:
        verdict = grades.get(ref)
        if verdict is not None and verdict.label == _IRRELEVANT:
            dropped.append(ref)
        else:
            kept.append(ref)
    report = {
        "prompt_version": GRADING_PROMPT_VERSION,
        "graded": len(grades),
        "kept": len(kept),
        "dropped": len(dropped),
        "dropped_refs": dropped,
        "ambiguous": [
            g.ref for g in grades.values() if g.label == _AMBIGUOUS
        ],
    }
    return kept, report


__all__ = [
    "GRADING_PROMPT_VERSION",
    "SYSTEM_EVIDENCE_GRADING",
    "EvidenceGrade",
    "build_grading_messages",
    "filter_irrelevant",
    "parse_grading",
]
