"""句子级上下文压缩（Contextual Compression 的轻量规则版）。

借鉴 athina-ai/rag-cookbooks `contextual_rag.ipynb`：检索到的文档先经压缩器
只保留与问题相关的句子，再送生成模型，减少噪声 token。

本项目实现刻意保持"机制形状"而非照搬：
- 纯规则（复用 BM25 分词做词面命中），零模型、stub 降级模式同样可用；
- 只压缩证据块的**正文**，`[E*]` 来源行原样保留（引用编号映射不受影响）；
- 不改动 `Evidence.text` 原文——引用逐字校验针对的是原文，压缩只作用于
  送进模型的 prompt 文本，因此绝不制造"证据与引用对不上"的假象；
- 表格 / 公式 / VLM 解读块跳过，避免把 HTML、LaTeX 结构切断。

独立版本 `CONTEXT_COMPRESS_VERSION = "context-lex-v1"`。
纯函数模块，无 IO —— 便于单测，也让"压缩掉了什么"可被证据检验。
"""
from __future__ import annotations

import re

from app.repositories.bm25_repo import tokenize

CONTEXT_COMPRESS_VERSION = "context-lex-v1"

# 中英文句末标点：保留分隔符，便于原样拼回
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？；])\s*|(?<=[.!?;])\s+|\n+")
# 明确点名的图/表/公式编号：命中即高分保留（常见用户追问方式）
_ANCHOR_RE = re.compile(r"(?:figure|fig\.?|图)\s*(\d+[a-zA-Z]?)|(?:table|tab\.?|表)\s*(\d+[a-zA-Z]?)|(?:eq(?:uation)?|公式)\s*(\d+)", re.I)
# 这些块含结构，按句切断会破坏 HTML / LaTeX，交给下游 _fit_budget 处理
_STRUCTURED_RE = re.compile(r"<table\b|LaTeX：|\$\$|【VLM 视觉解读】", re.I)


def _split_sentences(body: str) -> list[str]:
    parts = [p.strip() for p in _SENT_SPLIT_RE.split(body.strip()) if p.strip()]
    return parts or ([body.strip()] if body.strip() else [])


def _sentence_score(sentence: str, q_tokens: set[str], anchors: set[str]) -> float:
    toks = set(tokenize(sentence))
    if not toks:
        return 0.0
    overlap = len(toks & q_tokens) / max(1, len(q_tokens))
    hit = _ANCHOR_RE.findall(sentence)
    anchor_bonus = 0.0
    for fig, tab, eq in hit:
        for value in (fig, tab, eq):
            if value and value.lower() in anchors:
                anchor_bonus += 0.5
    return overlap + anchor_bonus


def compress_block(
    block: str, query: str, *, max_sentences: int = 6
) -> tuple[str, bool, int]:
    """压缩单个证据块；返回 (新块, 是否改变, 保留句子数)。

    规则：
    1. 首行 `[E*] 来源：...` 永远原样保留；
    2. 正文按中英文句末标点切句，按 query 词面命中 + 锚点命中打分；
    3. 高分句按**原文顺序**拼回（不重排，避免读者误解证据时序）；
    4. 句数未超上限、或正文含 HTML/LaTeX/VLM 结构时原样返回；
    5. 至少保留 1 句，避免把证据压成只有来源行的空壳。
    """
    if max_sentences <= 0:
        return block, False, 0
    lines = block.split("\n", 1)
    head = lines[0]
    body = lines[1].strip() if len(lines) > 1 else ""
    if not body or _STRUCTURED_RE.search(body):
        return block, False, 0

    sents = _split_sentences(body)
    if len(sents) <= max_sentences:
        return block, False, len(sents)

    q_tokens = set(tokenize(query))
    anchors = {m.lower() for hit in _ANCHOR_RE.findall(query) for m in hit if m}
    scored = [(_sentence_score(s, q_tokens, anchors), i, s) for i, s in enumerate(sents)]
    # 取分数最高的 max_sentences 句，再按原索引排序拼回
    chosen = sorted(scored, key=lambda x: (-x[0], x[1]))[:max_sentences]
    chosen.sort(key=lambda x: x[1])
    kept = [s for _, _, s in chosen]
    new_block = f"{head}\n{' '.join(kept)}"
    return new_block, new_block != block, len(kept)


def compress_blocks(
    blocks: list[str], query: str, *, max_sentences: int = 6, enabled: bool = True
) -> tuple[list[str], dict]:
    """批量压缩；返回 (新块列表, 报告)。失败与关闭时原样返回，不抛异常。"""
    report = {
        "version": CONTEXT_COMPRESS_VERSION,
        "enabled": enabled,
        "checked": len(blocks) if enabled else 0,
        "compressed": 0,
        "kept_sentences": 0,
    }
    if not enabled or not blocks or not query:
        return blocks, report

    out: list[str] = []
    for block in blocks:
        new, changed, kept = compress_block(block, query, max_sentences=max_sentences)
        out.append(new)
        if changed:
            report["compressed"] += 1
            report["kept_sentences"] += kept
    return out, report


__all__ = [
    "CONTEXT_COMPRESS_VERSION",
    "compress_block",
    "compress_blocks",
]
