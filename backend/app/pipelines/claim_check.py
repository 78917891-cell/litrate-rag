"""逐句主张核查（借鉴 awesome-ai-apps 的 Trustworthy RAG）。

与 `faithfulness.py` 的分工——两者互补，粒度不同：
- `faithfulness-v1` 在生成后做**整体**判定：答案是否被证据支撑、是否回答了问题；
- 本模块把答案拆成**逐条主张**，每条定位到最相关的证据块并给出支撑状态，
  回答的是"具体哪一句没有出处"，而不是"整体有没有问题"。

科研场景里整体判 false 帮助有限——作者需要知道是哪一句、缺什么证据。逐句核查
才能直接支撑"这句话来自哪篇论文哪一页"的审阅诉求。

规则版（`claim-lex-v1`），零模型、stub 降级同样可用：
1. 按中英文句末标点切句，丢弃过短或纯套话句（"根据上述证据"这类无信息量句子）；
2. 句内有显式引用锚点 `[E3]` 时，以该块为首选证据，同时仍算词面重合——
   锚点与内容对不上正是 `citation_check` 抓不到的"引用错配"，这里会显性降为 partial；
3. 无锚点时按 BM25 分词的词面重合挑选最佳证据块；
4. 重合率分档 → supported / partial / unsupported；
5. 含数字的句子额外要求该数字在证据中出现，否则降档（数值保真）。

保守原则（与项目其它增强信号一致）：
- 不改写答案，只写报告；
- 无证据或无答案时全部标 `unverifiable`，**不判幻觉**——"无从核查"不等于"编造"；
- 纯函数模块，无 IO，便于单测与被证据检验。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.repositories.bm25_repo import tokenize

CLAIM_CHECK_VERSION = "claim-lex-v1"

# 中英文句末标点；与 context_compression 保持同一套切分口径
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？；])\s*|(?<=[.!?;])\s+|\n+")
# 显式引用锚点：[E3] 或 [3]
_ANCHOR_RE = re.compile(r"\[E?(\d{1,2})\]")
# 句内数字：整数、小数、百分比、千分位
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*\s*%?")
# 纯套话 / 纯指代句：无独立事实主张，不参与核查
_FILLER_RE = re.compile(
    r"^(?:根据|依据|综上|因此|所以|总的来说|简而言之|如上|如下|见上|见下|参考|上述|以上)"
    r"|^(?:the above|as shown|in summary|therefore|overall)\b",
    re.I,
)

# 支撑档位阈值
SUPPORT_THRESHOLD = 0.42
PARTIAL_THRESHOLD = 0.18
MIN_CLAIM_CHARS = 8

STATUS_SUPPORTED = "supported"
STATUS_PARTIAL = "partial"
STATUS_UNSUPPORTED = "unsupported"
STATUS_UNVERIFIABLE = "unverifiable"


@dataclass(frozen=True)
class ClaimVerdict:
    """一条主张的核查结果。"""

    text: str
    status: str
    evidence_id: str = ""
    overlap: float = 0.0
    cited_evidence: str = ""  # 句中显式锚点指向的证据编号（可能为空）
    citation_matched: bool | None = None  # 锚点是否就是最佳匹配块；None=无锚点
    numbers: tuple[str, ...] = field(default_factory=tuple)
    numbers_ok: bool | None = None  # 数字是否都在证据中；None=句内无数字


@dataclass(frozen=True)
class ClaimReport:
    claims: tuple[ClaimVerdict, ...] = ()
    total: int = 0
    supported: int = 0
    partial: int = 0
    unsupported: int = 0
    unverifiable: int = 0
    coverage: float = 0.0  # supported / total
    citation_mismatch: int = 0  # 锚点与内容对不上的条数

    @property
    def ok(self) -> bool | None:
        """全部 supported 才算通过；含 unverifiable 且无 unsupported 时为 None。

        与 faithfulness 的 ok 语义保持一致：宁可给 unknown，也不误判幻觉。
        """
        if self.total == 0:
            return None
        if self.unsupported > 0:
            return False
        if self.unverifiable == self.total:
            return None
        return self.supported == self.total


def split_claims(answer: str) -> list[str]:
    """把答案切成可核查的主张句；过短与纯套话句被丢弃。"""
    body = (answer or "").strip()
    if not body:
        return []
    out: list[str] = []
    for part in _SENT_SPLIT_RE.split(body):
        text = part.strip()
        if len(text) < MIN_CLAIM_CHARS:
            continue
        if _FILLER_RE.search(text) and len(text) < 24:
            continue
        out.append(text)
    return out


def _number_key(token: str) -> str:
    """数字归一：去千分位、去空格、统一全角百分号。"""
    text = token.replace(",", "").replace(" ", "").replace("％", "%")
    return text.rstrip("%") if text.endswith("%") else text


def _numbers_in(text: str) -> tuple[str, ...]:
    seen: list[str] = []
    for raw in _NUMBER_RE.findall(text):
        key = _number_key(raw)
        if key and key not in seen:
            seen.append(key)
    return tuple(seen)


def _evidence_id_of(block: str) -> str:
    """证据块首行为 `[E3] 来源：…`，从中取编号。"""
    head = block.split("\n", 1)[0]
    hit = _ANCHOR_RE.search(head)
    return f"E{hit.group(1)}" if hit else ""


def _overlap(claim_tokens: set[str], block_text: str) -> float:
    block_tokens = set(tokenize(block_text))
    if not claim_tokens or not block_tokens:
        return 0.0
    return len(claim_tokens & block_tokens) / len(claim_tokens)


def verify_claim(claim: str, blocks: list[str]) -> ClaimVerdict:
    """对单条主张找最佳证据块并判定支撑档位。"""
    numbers = _numbers_in(claim)
    if not blocks:
        return ClaimVerdict(
            text=claim, status=STATUS_UNVERIFIABLE, numbers=numbers
        )

    claim_tokens = set(tokenize(claim))
    if not claim_tokens:
        return ClaimVerdict(
            text=claim, status=STATUS_UNVERIFIABLE, numbers=numbers
        )

    anchor_hit = _ANCHOR_RE.search(claim)
    cited = f"E{anchor_hit.group(1)}" if anchor_hit else ""

    # 逐个块算重合，取最高分；同分时优先显式锚点指向的块
    best_id = ""
    best_score = 0.0
    for block in blocks:
        score = _overlap(claim_tokens, block)
        block_id = _evidence_id_of(block)
        if score > best_score or (score == best_score and cited and block_id == cited):
            best_score = score
            best_id = block_id

    best_block = next(
        (b for b in blocks if _evidence_id_of(b) == best_id), blocks[0]
    )
    if not best_id:
        best_id = _evidence_id_of(best_block)

    numbers_ok: bool | None = None
    if numbers:
        haystack = _number_key(best_block)
        numbers_ok = all(n in haystack for n in numbers)

    if best_score >= SUPPORT_THRESHOLD:
        status = STATUS_SUPPORTED
    elif best_score >= PARTIAL_THRESHOLD:
        status = STATUS_PARTIAL
    else:
        status = STATUS_UNSUPPORTED

    # 数值不在证据中 → 降一档，避免"数值被悄悄换掉"仍算完全支撑
    if status == STATUS_SUPPORTED and numbers_ok is False:
        status = STATUS_PARTIAL

    citation_matched: bool | None = None
    if cited:
        citation_matched = cited == best_id
        # 引用错配：锚点指向的块并非内容最匹配的块，显性降档
        if not citation_matched and status == STATUS_SUPPORTED:
            status = STATUS_PARTIAL

    return ClaimVerdict(
        text=claim,
        status=status,
        evidence_id=best_id,
        overlap=round(best_score, 4),
        cited_evidence=cited,
        citation_matched=citation_matched,
        numbers=numbers,
        numbers_ok=numbers_ok,
    )


def check_claims(answer: str, blocks: list[str]) -> ClaimReport:
    """批量核查；答案为空或证据为空时全部标 unverifiable，绝不判幻觉。"""
    claims = split_claims(answer)
    if not claims:
        return ClaimReport()

    verdicts = [verify_claim(c, blocks) for c in claims]
    supported = sum(1 for v in verdicts if v.status == STATUS_SUPPORTED)
    partial = sum(1 for v in verdicts if v.status == STATUS_PARTIAL)
    unsupported = sum(1 for v in verdicts if v.status == STATUS_UNSUPPORTED)
    unverifiable = sum(1 for v in verdicts if v.status == STATUS_UNVERIFIABLE)
    mismatch = sum(1 for v in verdicts if v.citation_matched is False)
    total = len(verdicts)
    return ClaimReport(
        claims=tuple(verdicts),
        total=total,
        supported=supported,
        partial=partial,
        unsupported=unsupported,
        unverifiable=unverifiable,
        coverage=round(supported / total, 4) if total else 0.0,
        citation_mismatch=mismatch,
    )


def to_report(report: ClaimReport, *, max_items: int = 12) -> dict:
    """转成可写进响应 / trace 的报告（最多保留 max_items 条明细）。"""
    return {
        "version": CLAIM_CHECK_VERSION,
        "total": report.total,
        "supported": report.supported,
        "partial": report.partial,
        "unsupported": report.unsupported,
        "unverifiable": report.unverifiable,
        "coverage": report.coverage,
        "citation_mismatch": report.citation_mismatch,
        "ok": report.ok,
        "claims": [
            {
                "text": v.text[:200],
                "status": v.status,
                "evidence_id": v.evidence_id,
                "overlap": v.overlap,
                "cited_evidence": v.cited_evidence,
                "citation_matched": v.citation_matched,
                "numbers_ok": v.numbers_ok,
            }
            for v in report.claims[:max_items]
        ],
    }


def summary_line(report: ClaimReport) -> str:
    """给 StageInfo.detail 用的一行摘要。"""
    if report.total == 0:
        return "无可核查主张"
    return (
        f"逐句核查 {report.total} 条：支撑 {report.supported} / 部分 {report.partial} / "
        f"未支撑 {report.unsupported} / 无从核查 {report.unverifiable}，"
        f"覆盖率 {report.coverage:.0%}"
        + (f"，引用错配 {report.citation_mismatch} 条" if report.citation_mismatch else "")
    )


__all__ = [
    "CLAIM_CHECK_VERSION",
    "ClaimVerdict",
    "ClaimReport",
    "STATUS_SUPPORTED",
    "STATUS_PARTIAL",
    "STATUS_UNSUPPORTED",
    "STATUS_UNVERIFIABLE",
    "split_claims",
    "verify_claim",
    "check_claims",
    "to_report",
    "summary_line",
]
