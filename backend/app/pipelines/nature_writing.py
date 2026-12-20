"""Nature 写作规范检查器（借鉴 nature-skills 的 stance / nature-abstract / consistency-sweep）。

回答"这段文字像不像 Nature 论文的写法"，检查四件事：
1. 主张校准  check_overclaim —— 无依据的首创/革命/绝对化词；
2. 语气对齐  check_hedge_alignment —— 证据 may/suggest，结论不得写成 does/shows
   （复用 evidence_boundary.check_modality，不重复造词表）；
3. 证据链    check_evidence_chain —— Nature 摘要的"缺口→做法→发现→证据/边界→意义"五环；
4. 数值精度  check_numeric_precision —— 同一数值在同一文本中出现不同小数位。

设计约束与项目其它检查一致：
- 纯函数、零 IO、零联网、stub 可用；
- 只写报告，不改写文本；
- 命中只作"待核对"提示（warning），不假装是自动纠错。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.pipelines.evidence_boundary import check_modality

NATURE_WRITING_VERSION = "nature-writing-lex-v1"

SEV_WARNING = "warning"
SEV_INFO = "info"

# 1) 无依据的首创/革命/绝对化词（stance.md: remove unsupported novelty/universal claims）
_OVERCLAIM_RE = re.compile(
    r"(?<![\w-])(first ever|for the first time|world['’]s first|unprecedented|"
    r"revolutionary|groundbreaking|pioneering)(?![\w-])"
    r"|(首次|首创|前所未有|革命性|颠覆性|史无前例|世界首个|填补空白)"
    r"|(必然|绝对|百分之百|100\s*%|完全解决|彻底解决|所有场景|所有情况)",
    re.IGNORECASE,
)

# 2) 证据链五环的信号词（nature-abstract.md 的 move order）
CHAIN_ROLES = {
    "gap": (
        "缺口", "尚未", "未解决", "问题", "局限", "不足", "挑战",
        "unresolved", "remains unclear", "gap", "challenge",
    ),
    "design": (
        "做法", "方法", "提出", "设计", "框架", "本文",
        "we propose", "we present", "method", "approach",
    ),
    "discovery": (
        "发现", "表明", "显示", "结果", "达到", "改善", "提升",
        "we found", "show", "reveal", "result",
    ),
    "boundary": (
        "边界", "适用", "条件", "局限", "限制", "仅", "只在",
        "boundary", "limitation", "only when", "under",
    ),
    "payoff": (
        "意义", "影响", "改变", "启发", "价值", "有助于",
        "implication", "enable", "suggest", "why it matters",
    ),
}

# 3) 数值精度：只抓带小数点的数，避免年份/版本号干扰
#    尾部允许句子结束的 "."（如 "0.775."），但仍排除 "1.2.3" 这类版本号
_DECIMAL_RE = re.compile(r"(?<![\w.])(\d+\.\d+)(?!\w|\.\d)")


@dataclass(frozen=True)
class WritingFinding:
    """一条写作规范发现。"""

    code: str
    severity: str
    detail: str
    evidence: str = ""

    def to_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity,
                "detail": self.detail, "evidence": self.evidence}


@dataclass(frozen=True)
class WritingReport:
    """写作规范检查报告。"""

    version: str = NATURE_WRITING_VERSION
    findings: tuple[WritingFinding, ...] = field(default_factory=tuple)
    chain_status: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "findings": [f.to_dict() for f in self.findings],
            "chain_status": dict(self.chain_status),
        }


def check_overclaim(text: str) -> list[WritingFinding]:
    """扫描无依据的首创/革命/绝对化词。命中只提示待核对，不自动改写。"""
    text = text or ""
    findings: list[WritingFinding] = []
    seen: set[str] = set()
    for m in _OVERCLAIM_RE.finditer(text):
        token = m.group(0)
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        start, end = max(0, m.start() - 12), min(len(text), m.end() + 12)
        findings.append(WritingFinding(
            code="overclaim_lexicon",
            severity=SEV_WARNING,
            detail=f"出现强断言词「{token}」：核对证据原文是否真的支持；无依据则改为校准表述",
            evidence=text[start:end].replace("\n", " "),
        ))
    return findings


def check_hedge_alignment(claim: str, evidence: str) -> list[WritingFinding]:
    """证据 may/suggest → 结论不得写成 does/shows。复用 evidence_boundary 的判定。"""
    findings: list[WritingFinding] = []
    for f in check_modality(claim or "", evidence or ""):
        findings.append(WritingFinding(
            code="hedge_misaligned",
            severity=SEV_WARNING,
            detail=f.detail,
            evidence=f.evidence,
        ))
    return findings


def check_evidence_chain(text: str) -> dict[str, str]:
    """检查 Nature 摘要式证据链五环是否都出现：present / missing。"""
    low = (text or "").lower()
    return {
        role: ("present" if any(k.lower() in low for k in keywords) else "missing")
        for role, keywords in CHAIN_ROLES.items()
    }


def check_numeric_precision(text: str) -> list[WritingFinding]:
    """同一数值在文本中出现不同小数位（如 0.775 与 0.7750）→ 提示统一精度。"""
    text = text or ""
    values: dict[Decimal, set[str]] = {}
    for m in _DECIMAL_RE.finditer(text):
        token = m.group(1)
        try:
            value = Decimal(token)
        except InvalidOperation:
            continue
        values.setdefault(value, set()).add(token)
    findings: list[WritingFinding] = []
    for value, tokens in values.items():
        if len(tokens) > 1:
            findings.append(WritingFinding(
                code="numeric_precision_variant",
                severity=SEV_WARNING,
                detail=f"数值 {value} 出现多种精度：{sorted(tokens)}；统一为同一精度",
                evidence=", ".join(sorted(tokens)),
            ))
    return findings


def review_writing(text: str, evidence: str | None = None,
                   require_chain: bool = False) -> WritingReport:
    """主入口：检查一段文本符合 Nature 写作规范的情况。

    args:
        text:          待检查文本（答案/研读报告/文档段落）
        evidence:      可选，证据原文；给了就做 hedge 对齐检查
        require_chain: 是否把"证据链五环缺失"也算发现（整篇研读报告用）
    """
    findings: list[WritingFinding] = []
    findings += check_overclaim(text)
    findings += check_numeric_precision(text)
    if evidence is not None:
        findings += check_hedge_alignment(text, evidence)

    chain_status = check_evidence_chain(text)
    if require_chain:
        for role, status in chain_status.items():
            if status == "missing":
                findings.append(WritingFinding(
                    code="evidence_chain_missing",
                    severity=SEV_WARNING,
                    detail=f"证据链缺少「{role}」环节（Nature 摘要式写法要求缺口→做法→发现→证据/边界→意义）",
                ))

    return WritingReport(findings=tuple(findings), chain_status=chain_status)
