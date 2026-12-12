"""答案层轻量反思（借鉴 Reflexion / Self-RAG 的 answer grader 反馈回路）。

与 `agentic.py` 的分工：
- agentic.py 是**查询层**：审证据够不够，不够就改写查询二次检索；
- 本模块是**答案层**：审已经生成的答案哪里不足，输出结构化的"缺失要点"，
  由调用方决定是否带这些要点再检索并重新生成一次（严格限 1 轮）。

保守原则：
1. 反思判定本身不改写答案，只输出结论与缺失要点；
2. stub / 关闭 / 调用失败 / 解析失败一律判 sufficient=True（不触发重试），
   保证增强信号绝不打断或拖慢主链路；
3. 独立 Prompt `reflexion-v1`，不影响答案生成 Prompt v1.3。

纯函数模块，无 IO —— 便于单测，也让"为什么重试"这件事可被证据检验。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from app.adapters.llm import ChatMessage, TextPart

REFLEXION_PROMPT_VERSION = "reflexion-v1"

SYSTEM_REFLEXION = """你是学术论文 RAG 系统的答案审查员。给定用户问题、证据、系统生成的答案，判断答案是否充分回答了问题。

充分的标准：答案覆盖了问题的主要方面，且每个结论都有证据支撑。
不充分的情况：遗漏了问题明确要求的要点、只答了一半、或关键结论没有证据。

只输出严格 JSON（不要 Markdown 代码块、不要解释）：
{"sufficient": true/false, "missing": ["缺失要点1", "缺失要点2"], "reason": "一句话"}

规则：
1. sufficient=true 时 missing 必须为空数组；
2. missing 最多 3 条，每条是简短的检索关键词或要点，用于指导二次检索，不要写整句话；
3. 拿不准就判 sufficient=true（宁可不重试，也不要无谓翻案）。"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)
_TRUE_TOKENS = {"true", "1", "yes", "是", "充分"}


@dataclass(frozen=True)
class ReflexionVerdict:
    sufficient: bool = True
    missing: tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""

    @property
    def should_retry(self) -> bool:
        return not self.sufficient and bool(self.missing)


def build_reflexion_messages(
    question: str, answer: str, blocks: list[str]
) -> list[ChatMessage]:
    evidence = "\n\n".join(blocks)[:6000]
    user = (
        f"【用户问题】\n{question}\n\n"
        f"【证据】\n{evidence}\n\n"
        f"【系统生成的答案】\n{answer[:4000]}\n\n"
        "【反思结论 JSON】"
    )
    return [ChatMessage.system(SYSTEM_REFLEXION), ChatMessage.user(TextPart(user))]


def parse_reflexion(text: str, max_missing: int = 3) -> ReflexionVerdict:
    """解析反思结论；解析失败一律 sufficient=True，避免无谓重试。"""
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    if not raw:
        return ReflexionVerdict()
    parsed: object = None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return ReflexionVerdict()
    if not isinstance(parsed, dict):
        return ReflexionVerdict()

    value = parsed.get("sufficient")
    if isinstance(value, bool):
        sufficient = value
    elif value is None:
        sufficient = True
    else:
        sufficient = str(value).strip().lower() in _TRUE_TOKENS

    missing_raw = parsed.get("missing")
    missing: list[str] = []
    if isinstance(missing_raw, list):
        for item in missing_raw:
            s = str(item).strip()[:80]
            if s and s not in missing:
                missing.append(s)
            if len(missing) >= max_missing:
                break
    if sufficient:
        missing = []
    return ReflexionVerdict(
        sufficient=sufficient,
        missing=tuple(missing),
        reason=str(parsed.get("reason") or "")[:200],
    )


def to_report(verdict: ReflexionVerdict, retried: bool = False) -> dict:
    return {
        "prompt_version": REFLEXION_PROMPT_VERSION,
        "sufficient": verdict.sufficient,
        "missing": list(verdict.missing),
        "reason": verdict.reason,
        "retried": retried,
    }


__all__ = [
    "REFLEXION_PROMPT_VERSION",
    "SYSTEM_REFLEXION",
    "ReflexionVerdict",
    "build_reflexion_messages",
    "parse_reflexion",
    "to_report",
]
