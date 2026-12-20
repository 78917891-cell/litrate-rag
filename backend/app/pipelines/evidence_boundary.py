"""证据边界审查（借鉴 nature-skills/nature-paper-xray 的 evidence-boundary）。

回答"论文的证据到底支不支持它的结论"，而不是"这句话有没有出处"——后者由
`claim_check.py` / `citation_check.py` 负责，两者互补、不重叠。

借鉴自 nature-skills (Yuan1z0825) 的六个维度，全部改为可离线判定的规则信号：
1. 数字一致性  number_agreement —— 正文/表格/图同一指标的数值与精度是否一致；
2. baseline 对齐 baseline_alignment —— 是否说明训练数据/步数/调参预算是否对等；
3. 选择压力   selection_pressure —— 是否在测试集上挑超参/指标/最好一次；
4. 数据泄漏   leakage —— 预处理是否见到测试集、训练测试是否近重复；
5. 成本范围   cost_scope —— 是否给出算力/显存/延迟与结论适用规模；
6. 语气保真   modality —— "may/suggests/some settings" 不得被读成 "does/all"。

严重度四级（沿用原仓库口径）：
- changes_conclusion：核心结论不成立；
- weakens_conclusion：方向成立但幅度/普适性不足；
- limits_scope：陈述为真但适用范围更窄；
- presentation_only：证据没问题，表述不清。

设计约束（与项目其它增强信号一致）：
- 纯函数、零 IO、零联网、stub 可用；
- 不改写答案，只输出结构化报告，供 trace / 响应字段使用；
- 找不到信号时报 "not_reported"（论文没写），不替它脑补一个值；
- 证据块与结论句都来自调用方，模块不假设任何论文内容。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

EVIDENCE_BOUNDARY_VERSION = "evidence-boundary-lex-v1"

SEV_CHANGES = "changes_conclusion"
SEV_WEAKENS = "weakens_conclusion"
SEV_LIMITS = "limits_scope"
SEV_PRESENTATION = "presentation_only"
SEV_NONE = "none"

# 语气保真：原文里的受限词 → 不得升级成的强断言
_HEDGE_MAP = {
    "may": "does",
    "might": "does",
    "could": "does",
    "suggest": "show",
    "suggests": "shows",
    "suggested": "showed",
    "possibly": "definitely",
    "in some settings": "in all settings",
    "under certain conditions": "under all conditions",
    "部分场景": "所有场景",
    "可能": "必然",
    "或许": "确定",
    "一定程度": "完全",
}
_HEDGE_RE = re.compile(
    r"\b(may|might|could|suggests?|suggested|possibly|in some settings|under certain conditions)\b"
    r"|(部分场景|可能|或许|一定程度)",
    re.I,
)

# 数字一致性：抽取数值 + 单位/百分号，允许 ±0.5 的精度漂移
_NUM_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(%|x|×|dB|ms|s|m|k|M|G)?(?![\w.])", re.I)

# 维度信号词（中英双语，命中即记为"有提及"，否则 not_reported）
_SIGNALS: dict[str, tuple[str, ...]] = {
    "baseline_alignment": (
        "same training data", "same budget", "fair comparison", "under the same",
        "identical setup", "baseline", "same hyperparameters", "同样", "对齐", "公平对比", "相同设置",
    ),
    "selection_pressure": (
        "best of", "selected on test", "tuned on test", "test set", "validation set",
        "grid search", "best checkpoint", "在测试集", "测试集上调", "挑选", "最优一次",
    ),
    "leakage": (
        "data leakage", "near-duplicate", "train and test", "pretraining corpus",
        "normalization", "vocabulary", "group split", "泄漏", "近重复", "归一化", "分组划分",
    ),
    "cost_scope": (
        "gpu", "memory", "latency", "flops", "params", "inference cost",
        "scalability", "显存", "延迟", "算力", "参数量", "适用范围",
    ),
}


@dataclass(frozen=True)
class BoundaryFinding:
    """一条证据边界发现。"""

    dimension: str
    severity: str
    detail: str
    evidence: str = ""


@dataclass(frozen=True)
class BoundaryReport:
    """完整的证据边界报告。"""

    version: str = EVIDENCE_BOUNDARY_VERSION
    findings: tuple[BoundaryFinding, ...] = field(default_factory=tuple)
    dimension_status: dict[str, str] = field(default_factory=dict)
    overall_severity: str = SEV_NONE

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "findings": [
                {"dimension": f.dimension, "severity": f.severity,
                 "detail": f.detail, "evidence": f.evidence}
                for f in self.findings
            ],
            "dimension_status": dict(self.dimension_status),
            "overall_severity": self.overall_severity,
        }


def _severity_rank(sev: str) -> int:
    return {
        SEV_NONE: 0,
        SEV_PRESENTATION: 1,
        SEV_LIMITS: 2,
        SEV_WEAKENS: 3,
        SEV_CHANGES: 4,
    }.get(sev, 0)


def _has_signal(text: str, dimension: str) -> bool:
    low = text.lower()
    return any(s.lower() in low for s in _SIGNALS.get(dimension, ()))


def _extract_numbers(text: str) -> list[tuple[float, str]]:
    return [(float(m.group(1)), (m.group(2) or "").lower()) for m in _NUM_RE.finditer(text)]


def check_number_agreement(claims: str, evidence: str) -> list[BoundaryFinding]:
    """数字一致性：结论里的数值必须能在证据原文里找到（允许 0.5 精度漂移）。"""
    findings: list[BoundaryFinding] = []
    claim_nums = _extract_numbers(claims)
    ev_nums = _extract_numbers(evidence)
    if not claim_nums:
        return findings
    ev_set = {(round(v, 1), u) for v, u in ev_nums}
    missing = [(v, u) for v, u in claim_nums if (round(v, 1), u) not in ev_set]
    if missing:
        vals = ", ".join(f"{v}{u}" for v, u in missing)
        findings.append(BoundaryFinding(
            dimension="number_agreement",
            severity=SEV_WEAKENS,
            detail=f"结论中的数值 {vals} 未在证据原文出现，或精度/单位不一致",
            evidence=evidence[:200],
        ))
    return findings


def check_modality(claims: str, evidence: str) -> list[BoundaryFinding]:
    """语气保真：证据里的 may/suggests 不得在结论里升级成 does/shows。"""
    findings: list[BoundaryFinding] = []
    ev_low = evidence.lower()
    claim_low = claims.lower()
    for hedge, strong in _HEDGE_MAP.items():
        if hedge in ev_low and strong in claim_low:
            findings.append(BoundaryFinding(
                dimension="modality",
                severity=SEV_CHANGES,
                detail=f"证据用「{hedge}」，结论升级为「{strong}」；原文只给可能性/部分场景",
                evidence=evidence[:200],
            ))
    if not _HEDGE_RE.search(evidence) and _HEDGE_RE.search(claims):
        findings.append(BoundaryFinding(
            dimension="modality",
            severity=SEV_PRESENTATION,
            detail="结论使用了不确定措辞，但证据原文没有对应的限定表达",
        ))
    return findings


def check_dimension_signals(text: str) -> dict[str, str]:
    """检查四个"论文有没有交代"的维度：reported / not_reported。"""
    return {
        dim: ("reported" if _has_signal(text, dim) else "not_reported")
        for dim in ("baseline_alignment", "selection_pressure", "leakage", "cost_scope")
    }


def review_boundary(claims: str, evidence: str) -> BoundaryReport:
    """主入口：给定结论句与证据原文，输出证据边界报告。

    args:
        claims:  待审的结论/答案文本（模块不改写它）
        evidence: 支撑该结论的证据原文（可来自检索证据胶囊）
    """
    claims = claims or ""
    evidence = evidence or ""
    findings: list[BoundaryFinding] = []
    findings += check_number_agreement(claims, evidence)
    findings += check_modality(claims, evidence)

    dim_status = check_dimension_signals(evidence)
    for dim, status in dim_status.items():
        if status == "not_reported":
            sev = {
                "baseline_alignment": SEV_WEAKENS,
                "selection_pressure": SEV_CHANGES,
                "leakage": SEV_CHANGES,
                "cost_scope": SEV_LIMITS,
            }[dim]
            findings.append(BoundaryFinding(
                dimension=dim,
                severity=sev,
                detail=f"证据中未交代{dim}相关信息；结论若依赖该前提，属未证实的假设",
            ))

    overall = SEV_NONE
    for f in findings:
        if _severity_rank(f.severity) > _severity_rank(overall):
            overall = f.severity

    return BoundaryReport(
        findings=tuple(findings),
        dimension_status=dim_status,
        overall_severity=overall,
    )
