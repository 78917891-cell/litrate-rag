"""RCS：逐块语境化摘要 + 相关度打分 + 阈值筛选（借鉴 paper-qa 的 RCS）。

paper-qa 的做法是：取 top-k chunk 后，逐个交给 LLM 生成「结合当前问题的约 100 词摘要」并打分，
再用 LLM 重打分筛掉低相关项，最后只用少数摘要生成答案。它的两个关键旋钮是
`evidence_k`（候选数）≠ `answer_max_sources`（最终进答案的来源数），中间靠
`evidence_relevance_score_cutoff`（默认 1，inclusive）筛。

**Literag 的适配（这是与 paper-qa 最重要的差异，改之前务必看完）**：
1. 摘要必须是**原文句子的子集**（抽取式），不允许改写。原因是本项目的
   `citation_check` 要求「引用 snippet 逐字命中证据原文」，一旦摘要改写过措辞，
   所有引用都会判失效。
2. 摘要只用于「筛选 / 排序 / 提示生成模型先看哪几句」，不改写塞进 prompt 的证据原文。
3. 打分 1–10 分制，cutoff 默认 1.0（inclusive）＝全部保留，与 paper-qa 默认一致；
   只有显式调高才真的裁剪。若全部低于 cutoff，守底保留最高分 1 条并记 `floor_applied`，
   避免「预算/阈值裁空 → 整题拒答」这种 P16 失败模式（contextual_summary 自己不该造出拒答）。

纯规则实现，零模型、stub 环境可用；有 LLM 时也只用于挑句子与打分，仍然只返回原文句子。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.repositories.bm25_repo import tokenize

CONTEXTUAL_SUMMARY_VERSION = "rcs-lex-v1"

SCORE_FLOOR = 1.0
SCORE_CEIL = 10.0
MIN_SENTENCE_CHARS = 12
DEFAULT_MAX_SENTENCES = 2

# 句子边界：中英文句末标点，后接空白或结尾
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|(?<=\.)\s+(?=[A-Z（(])")
# 块首那行「[E1] 来源：论文《…》第 3 页（正文）」不参与摘要
_HEADER_RE = re.compile(r"^\s*\[E\d+\]\s*来源[:：]")
_ANCHOR_RE = re.compile(r"(?:figure|fig\.?|图)\s*(\d+)", re.I)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True)
class BlockSummary:
    """一条证据的语境化摘要。key_sentences 全部是原文子串。"""

    ref: str
    score: float
    key_sentences: tuple[str, ...]
    coverage: float
    anchor_hit: bool


def _evidence_ref(block: str) -> str:
    m = re.match(r"\s*\[(E\d+)\]", block)
    return m.group(1) if m else ""


def _body_of(block: str) -> str:
    """去掉块首来源行，只留可切成句的正文部分。"""
    lines = [ln for ln in block.splitlines() if not _HEADER_RE.match(ln)]
    return "\n".join(lines)


def split_sentences(text: str) -> list[str]:
    """按句末标点切句，丢掉过短片段与纯标记行。"""
    out: list[str] = []
    for raw in _SENT_SPLIT_RE.split(text or ""):
        sent = (raw or "").strip()
        if len(sent) < MIN_SENTENCE_CHARS:
            continue
        out.append(sent)
    return out


def _anchor_of(question: str) -> str:
    m = _ANCHOR_RE.search(question or "")
    return m.group(1) if m else ""


def score_block(question: str, block: str) -> tuple[float, float, bool]:
    """返回 (1–10 分, 词面覆盖率, 是否命中图/表编号)。

    打分刻意做成可手算的线性式，评审能照着复核：
        score = 1 + 9 × clamp(0.75 × 覆盖率 + 并集奖励, 0, 1)
    覆盖率为 0 时得 1.0 分——正好等于默认 cutoff，即「默认不裁任何证据」。
    """
    q_tokens = set(tokenize(question or ""))
    body = _body_of(block)
    b_tokens = set(tokenize(body))
    if not q_tokens:
        coverage = 0.0
    else:
        coverage = len(q_tokens & b_tokens) / len(q_tokens)

    bonus = 0.0
    anchor = _anchor_of(question)
    # 用 (?!\d) 而不是 \b 收尾：CJK 字符也算 \w，"图3的架构" 里 3 后面就没有词边界，
    # \b 会让中文问法永远命中不了图号。
    anchor_hit = bool(anchor) and bool(
        re.search(rf"(?:figure|fig\.?|图|table|表)\s*{re.escape(anchor)}(?!\d)", body, re.I)
    )
    if anchor_hit:
        bonus += 0.25
    if _NUMBER_RE.search(question or "") and _NUMBER_RE.search(body):
        bonus += 0.05

    raw = min(1.0, max(0.0, 0.75 * coverage + bonus))
    return round(SCORE_FLOOR + (SCORE_CEIL - SCORE_FLOOR) * raw, 2), round(coverage, 4), anchor_hit


def extract_key_sentences(
    question: str, block: str, max_sentences: int = DEFAULT_MAX_SENTENCES
) -> tuple[str, ...]:
    """挑出与问题最相关的几句，**只从原文里取**，不做任何改写。"""
    if max_sentences <= 0:
        return ()
    body = _body_of(block)
    sentences = split_sentences(body)
    if not sentences:
        return ()
    q_tokens = set(tokenize(question or ""))
    if not q_tokens:
        return tuple(sentences[:max_sentences])

    scored: list[tuple[float, int, str]] = []
    for pos, sent in enumerate(sentences):
        s_tokens = set(tokenize(sent))
        hit = len(q_tokens & s_tokens) / len(q_tokens)
        # 同分时保留靠前的句子，保证结果稳定可复现
        scored.append((hit, -pos, sent))
    scored.sort(reverse=True)
    chosen = [s for hit, _, s in scored[:max_sentences] if hit > 0]
    if not chosen:
        chosen = sentences[:1]
    return tuple(chosen)


def summarize_blocks(
    question: str, blocks: list[str], max_sentences: int = DEFAULT_MAX_SENTENCES
) -> list[BlockSummary]:
    out: list[BlockSummary] = []
    for block in blocks:
        score, coverage, anchor_hit = score_block(question, block)
        out.append(
            BlockSummary(
                ref=_evidence_ref(block),
                score=score,
                key_sentences=extract_key_sentences(question, block, max_sentences),
                coverage=coverage,
                anchor_hit=anchor_hit,
            )
        )
    return out


def select_summaries(
    summaries: list[BlockSummary],
    *,
    cutoff: float = SCORE_FLOOR,
    max_sources: int = 0,
) -> tuple[list[int], dict]:
    """按 cutoff 与 max_sources 选出要保留的下标（保持分数降序）。

    返回 (kept_positions, report)。report 可直接塞进检索轨迹/响应，说明「谁被裁了、为什么」。
    """
    total = len(summaries)
    if total == 0:
        return [], {
            "version": CONTEXTUAL_SUMMARY_VERSION,
            "checked": 0,
            "cutoff": cutoff,
            "max_sources": max_sources,
            "kept": [],
            "dropped": [],
            "floor_applied": False,
        }

    order = sorted(range(total), key=lambda i: (-summaries[i].score, i))
    passed = [i for i in order if summaries[i].score >= cutoff]
    floor_applied = False
    if not passed:
        # 全被裁掉时保底留最高分一条：RCS 自己不该把证据裁空导致整题拒答
        passed = [order[0]]
        floor_applied = True

    kept = passed
    if max_sources and max_sources > 0:
        kept = passed[:max_sources]

    kept_set = set(kept)
    dropped = [
        {"ref": summaries[i].ref, "score": summaries[i].score}
        for i in order
        if i not in kept_set
    ]
    # 按裁剪前（passed）算，而不是裁剪后的 kept：max_sources 只留 1 条时
    # 单元素列表永远「有序」，会把「最优证据其实原本排在最后」这件事藏掉。
    reordered = passed != sorted(passed)
    report = {
        "version": CONTEXTUAL_SUMMARY_VERSION,
        "checked": total,
        "cutoff": cutoff,
        "max_sources": max_sources,
        "kept": [summaries[i].ref for i in kept],
        "dropped": dropped,
        "floor_applied": floor_applied,
        "reordered": reordered,
    }
    return kept, report


def summary_line(report: dict) -> str:
    """给检索轨迹用的一行人话。"""
    if not report or report.get("checked", 0) == 0:
        return "无可摘要证据"
    kept = len(report.get("kept") or [])
    dropped = len(report.get("dropped") or [])
    line = (
        f"{report['version']}: 审 {report['checked']} 条 → 留 {kept} 条"
        f"（cutoff={report['cutoff']}"
        + (f" / max_sources={report['max_sources']}" if report.get("max_sources") else "")
        + f"；裁掉 {dropped} 条）"
    )
    if report.get("floor_applied"):
        line += "；全部低于 cutoff，守底保留最高分 1 条"
    return line


__all__ = [
    "CONTEXTUAL_SUMMARY_VERSION",
    "SCORE_FLOOR",
    "SCORE_CEIL",
    "BlockSummary",
    "split_sentences",
    "score_block",
    "extract_key_sentences",
    "summarize_blocks",
    "select_summaries",
    "summary_line",
]
