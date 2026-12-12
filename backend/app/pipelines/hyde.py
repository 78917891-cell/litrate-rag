"""HyDE 假设文档生成（Hypothetical Document Embeddings）。

借鉴 athina-ai/rag-cookbooks `hyde_rag.ipynb` 的机制形状：
不让「问题」直接去匹配「文献」，而是先用 LLM 写一段「假设能回答该问题的论文片段」，
再用这段假设文档去向量召回——假设文档在措辞/术语上更接近真实论文，
从而缓解中文提问与英文论文库之间的语义错位。

与已有 `query_plan.expand_query`（词典双语扩展）的分工：
- expand_query 是确定的术语映射，零模型、永远可用；
- HyDE 是模型生成的上下文片段，只在 LLM 可用时启用，失败自动回退到原检索。

这是独立 Prompt 版本 `hyde-v1`，不影响答案生成 Prompt v1.3。
纯函数模块，无 IO —— 便于单测，也让「假设文档」这件事可被证据检验。
"""
from __future__ import annotations

import re

from app.adapters.llm import ChatMessage, TextPart

HYDE_PROMPT_VERSION = "hyde-v1"

SYSTEM_HYDE = """你是一名学术论文检索助手。用户会给你一个问题（可能是中文），
你要写一段「假设存在于某篇英文论文里的回答片段」，用来帮助在英文论文库中检索。

要求：
1. 用英文写 2~4 句话，像论文的摘要/方法段那样，包含可能的关键术语、方法名、指标名；
2. 只写假设片段本身，不要解释你在做什么，不要加引号、标题或 Markdown；
3. 不确定的具体数值不要编造，可用 "the reported metric" 这类占位表述；
4. 控制在 80 词以内，确保是检索用的稠密文本，不是给用户看的答案。"""

_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$", re.I)
_WRAP_RE = re.compile(r'^[\s"\'“”‘’]+|[\s"\'“”‘’]+$')


def build_hyde_messages(question: str) -> list[ChatMessage]:
    user = f"【用户问题】\n{question}\n\n【假设的英文论文片段】"
    return [ChatMessage.system(SYSTEM_HYDE), ChatMessage.user(TextPart(user))]


def parse_hyde(text: str, max_chars: int = 600) -> str:
    """清洗假设文档；空输出/异常输入返回空串，由调用方跳过 HyDE。"""
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    raw = _WRAP_RE.sub("", raw).strip()
    raw = re.sub(r"\s+", " ", raw)
    return raw[:max_chars]


__all__ = [
    "HYDE_PROMPT_VERSION",
    "SYSTEM_HYDE",
    "build_hyde_messages",
    "parse_hyde",
]
