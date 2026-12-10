"""Agentic 证据充分性判断：先审证据，再决定是否改写查询二次检索。

这是检索门禁的独立 Prompt，不改动答案生成 Prompt 的版本号（v1.3 仍指答案模板）。
无 API Key（stub LLM）或调用失败时直接判为「充分」，链路零中断。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.adapters.llm import ChatMessage, TextPart

AGENTIC_PROMPT_VERSION = "agentic-v1"

SYSTEM_SUFFICIENCY = """你是学术论文 RAG 系统的证据审查员。

只根据给定的【证据】判断：这些证据是否足以回答用户问题。

判定标准：
1. 证据直接覆盖问题要点，且有明确出处（论文/章节/页码/图表）→ sufficient=true。
2. 只沾边、缺少关键数值/方法细节/图表结论，或证据明显跑题 → sufficient=false。
3. 不要替用户回答问题，也不要补充论文之外的知识。

输出严格 JSON（不要 Markdown 代码块、不要解释）：
{"sufficient": true/false, "reason": "一句话说明", "rewrite": "sufficient=false 时给出更利于检索的中文/英文查询；充分时填空字符串"}"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


def build_sufficiency_messages(question: str, blocks: list[str]) -> list[ChatMessage]:
    body = "\n\n".join(blocks)[:6000]
    user = f"【用户问题】\n{question}\n\n【证据】\n{body}\n\n【JSON 判定】"
    return [ChatMessage.system(SYSTEM_SUFFICIENCY), ChatMessage.user(TextPart(user))]


@dataclass(frozen=True)
class SufficiencyVerdict:
    sufficient: bool
    reason: str = ""
    rewrite: str = ""


def parse_sufficiency(text: str) -> SufficiencyVerdict:
    """解析模型输出；格式不合法时按「充分」处理，宁可不重试也不打断回答。"""
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    if not raw:
        return SufficiencyVerdict(sufficient=True, reason="空输出，跳过二次检索")

    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        m_suff = re.search(r"sufficient\s*[:：]\s*(true|false)", raw, re.I)
        if not m_suff:
            return SufficiencyVerdict(sufficient=True, reason="无法解析判定，跳过二次检索")
        sufficient = m_suff.group(1).lower() == "true"
        m_reason = re.search(r"reason\s*[:：]\s*(.+)", raw, re.I)
        m_rewrite = re.search(r"rewrite\s*[:：]\s*(.+)", raw, re.I)
        return SufficiencyVerdict(
            sufficient=sufficient,
            reason=(m_reason.group(1).strip() if m_reason else "")[:200],
            rewrite=(m_rewrite.group(1).strip() if m_rewrite else "")[:500],
        )

    if not isinstance(data, dict):
        return SufficiencyVerdict(sufficient=True, reason="判定不是对象，跳过二次检索")
    return SufficiencyVerdict(
        sufficient=bool(data.get("sufficient", True)),
        reason=str(data.get("reason") or "")[:200],
        rewrite=str(data.get("rewrite") or "")[:500],
    )


__all__ = [
    "AGENTIC_PROMPT_VERSION",
    "SufficiencyVerdict",
    "build_sufficiency_messages",
    "parse_sufficiency",
]
