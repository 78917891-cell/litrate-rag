"""生成后忠实度校验（借鉴 Self-RAG 的 Hallucination / Answer Grader）。

与 `evidence_grading.py` 的分工：
- evidence_grading 在**生成前**逐条筛证据（相关性），剔除跑题证据；
- 本模块在**生成后**检查答案是否被证据支撑（忠实度）+ 是否回答了问题（相关性），
  两道关互补：前者管「喂给模型的料」，后者管「模型吐出的答案」。

保守原则（与项目其它增强信号一致）：
1. 不改写答案——只把结论写进 trace / 响应字段，供前端和评委看到"系统自检过"；
2. stub / 关闭 / 调用失败 / 解析失败一律判 "unknown"，绝不因此标记答案为幻觉；
3. 独立 Prompt `faithfulness-v1`，不影响答案生成 Prompt v1.3。

纯函数模块，无 IO —— 便于单测，也让"忠实度判定"这件事可被证据检验。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.adapters.llm import ChatMessage, TextPart

FAITHFULNESS_PROMPT_VERSION = "faithfulness-v1"

SYSTEM_FAITHFULNESS = """你是学术论文 RAG 系统的答案审查员。给定用户问题、证据与系统生成的答案，做两项独立判断：

1. grounded（忠实度）：答案里的事实性陈述是否都能在【证据】中找到依据？只要有一处关键数值、结论或出处是证据里没有的，就是 false。
2. relevant（相关性）：答案是否正面回答了用户问题？只复述证据但不回答问题就是 false。

规则：
1. 只依据给定证据字面判断，不引入论文之外的知识，也不要怀疑证据本身的真假；
2. 不要把"证据中未提及"这类诚实表述判为幻觉；
3. 拿不准时对应字段填 null，不要猜。

输出严格 JSON（不要 Markdown 代码块、不要解释）：
{"grounded": true/false/null, "relevant": true/false/null, "reason": "一句话"}"""

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)

# 结论档位：true / false / null(unknown)
TRUE_TOKENS = {"true", "1", "yes", "是", "忠实", "支撑", "相关"}
FALSE_TOKENS = {"false", "0", "no", "否", "幻觉", "未支撑", "不相关"}


@dataclass(frozen=True)
class FaithfulnessVerdict:
    grounded: bool | None = None  # 答案是否被证据支撑
    relevant: bool | None = None  # 答案是否回答了问题
    reason: str = ""

    @property
    def ok(self) -> bool | None:
        """两项都为 True 才整体通过；任一 False 则失败；有 unknown 则 unknown。"""
        if self.grounded is False or self.relevant is False:
            return False
        if self.grounded is None or self.relevant is None:
            return None
        return True


def build_faithfulness_messages(
    question: str, answer: str, blocks: list[str]
) -> list[ChatMessage]:
    evidence = "\n\n".join(blocks)[:6000]
    user = (
        f"【用户问题】\n{question}\n\n"
        f"【证据】\n{evidence}\n\n"
        f"【系统生成的答案】\n{answer[:4000]}\n\n"
        "【审查结果 JSON】"
    )
    return [ChatMessage.system(SYSTEM_FAITHFULNESS), ChatMessage.user(TextPart(user))]


def _to_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in TRUE_TOKENS:
        return True
    if text in FALSE_TOKENS:
        return False
    return None


def parse_faithfulness(text: str) -> FaithfulnessVerdict:
    """解析审查结果；解析失败返回全 unknown，由调用方按"未判定"处理。"""
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    if not raw:
        return FaithfulnessVerdict()
    parsed: object = None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return FaithfulnessVerdict()
    if not isinstance(parsed, dict):
        return FaithfulnessVerdict()
    return FaithfulnessVerdict(
        grounded=_to_bool(parsed.get("grounded")),
        relevant=_to_bool(parsed.get("relevant")),
        reason=str(parsed.get("reason") or "")[:200],
    )


def to_report(verdict: FaithfulnessVerdict) -> dict:
    """转成可写进响应 / trace 的报告。"""
    return {
        "prompt_version": FAITHFULNESS_PROMPT_VERSION,
        "grounded": verdict.grounded,
        "relevant": verdict.relevant,
        "ok": verdict.ok,
        "reason": verdict.reason,
    }


__all__ = [
    "FAITHFULNESS_PROMPT_VERSION",
    "SYSTEM_FAITHFULNESS",
    "FaithfulnessVerdict",
    "build_faithfulness_messages",
    "parse_faithfulness",
    "to_report",
]
