"""深读协议输出契约（借鉴 nature-skills/nature-paper-xray 的 deep-reading-protocol）。

原仓库协议要求深读报告包含六件东西：
1. 论文实际主张（去掉宣传性包装）；
2. 重建路径：失败 → 赌注 → 证据；
3. 承重判断：逐组件标 load-bearing / contributing / decoration / not established；
4. 关键公式的手算微例；
5. 证据边界（由 evidence_boundary.py 负责）；
6. 读者该带走什么、哪些问题仍开放。

本地化改造（避免 AI 味与自由发挥）：
- **不生成自由文本**。模块只输出结构化的"检查项 + 证据引用 + 状态"，
  由人按检查项写报告；这样既保留协议的严谨，又不产生套话。
- 承重判断用可核验信号驱动：消融实验命中 → load-bearing；对照实验命中 → contributing；
  明确说移除后无影响 → decoration；都没有 → not established（来源文档的标准答案）。
- 公式微例：检查论文是否给了符号定义、单位、可手算的例子，输出缺项清单，不代写微例。
- 重建清单：六条固定检查项，逐条标 reported / not_reported，附证据片段。

纯函数、零 IO、零联网、stub 可用。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

DEEP_READING_VERSION = "deep-reading-lex-v1"

LB_LOAD_BEARING = "load_bearing"
LB_CONTRIBUTING = "contributing"
LB_DECORATION = "decoration"
LB_NOT_ESTABLISHED = "not_established"

# 承重判断信号（中英双语）
# 注意：不要放裸 "without"（"compare against a version without X" 是对照实验，不是消融）
_SIG_ABLATION = ("ablation", "ablate", "ablation study", "remove this component",
                 "removed this component", "消融", "去掉该组件", "移除该组件")
_SIG_CONTROLLED = ("controlled comparison", "compared against", "we compare", "对照", "对比实验")
_SIG_NO_EFFECT = ("no effect", "does not affect", "survives without", "无影响", "移除后不")

# 公式微例信号
_SIG_SYMBOL = ("where", "denotes", "represents", "is defined as", "其中", "表示", "定义为")
_SIG_UNIT = ("unit", "units", "ms", "seconds", "bytes", "FLOPs", "单位", "秒", "字节")
_SIG_EXAMPLE = ("for example", "we instantiate", "plug in", " substituting", "例如", "代入", "取")

# 重建清单六项
_RECONSTRUCTION_ITEMS = (
    "prior_state_and_break",     # 之前 SOTA 是什么、什么被打破
    "headline_claim",            # 核心主张是哪句、哪个结果承载它
    "what_was_given_up",         # 为 headline 放弃了什么（普适性/成本/假设）
    "forced_choices",            # 哪些看似随意的选择其实被配置逼出来
    "falsification_test",        # 什么能证伪、作者做没做
    "hyperparameter_artifact",   # 主结果会不会是某个超参的假象
)


@dataclass(frozen=True)
class CheckItem:
    """一个结构化检查项。"""

    name: str
    status: str  # reported / not_reported
    evidence: str = ""


@dataclass(frozen=True)
class LoadBearingVerdict:
    """一个组件的承重判断。"""

    component: str
    verdict: str
    evidence: str = ""


@dataclass(frozen=True)
class DeepReadingReport:
    """深读协议的结构化输出。"""

    version: str = DEEP_READING_VERSION
    reconstruction: tuple[CheckItem, ...] = field(default_factory=tuple)
    load_bearing: tuple[LoadBearingVerdict, ...] = field(default_factory=tuple)
    formula_checks: tuple[CheckItem, ...] = field(default_factory=tuple)
    deliverable_slots: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "reconstruction": [
                {"name": c.name, "status": c.status, "evidence": c.evidence}
                for c in self.reconstruction
            ],
            "load_bearing": [
                {"component": v.component, "verdict": v.verdict, "evidence": v.evidence}
                for v in self.load_bearing
            ],
            "formula_checks": [
                {"name": c.name, "status": c.status, "evidence": c.evidence}
                for c in self.formula_checks
            ],
            "deliverable_slots": list(self.deliverable_slots),
        }


def _contains(text: str, signals: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(s.lower() in low for s in signals)


def _snippet(text: str, signal: str, width: int = 120) -> str:
    idx = text.lower().find(signal.lower())
    if idx < 0:
        return text[:width]
    return text[max(0, idx - 40):idx + width]


def _sentences_about(text: str, component: str) -> str:
    """只取提到该组件的句子——避免正文别处的消融误导其它组件的判定。"""
    if not component:
        return text
    parts = re.split(r"(?<=[.!?。！？])\s*|\n+", text)
    hits = [p for p in parts if component.lower() in p.lower()]
    return " ".join(hits)


def judge_load_bearing(component: str, evidence: str) -> LoadBearingVerdict:
    """按来源协议判断组件承重状态：该组件自己的消融句才认 load-bearing。

    关键：只看提到 component 的句子。正文里"对 A 做了消融"不能证明 B 承重——
    否则任何组件都因一处消融被误判为承重，正是来源协议要避免的"从篇幅推断"。
    """
    scoped = _sentences_about(evidence, component)
    if _contains(scoped, _SIG_ABLATION):
        return LoadBearingVerdict(component, LB_LOAD_BEARING, scoped[:200])
    if _contains(scoped, _SIG_NO_EFFECT):
        return LoadBearingVerdict(component, LB_DECORATION, scoped[:200])
    if _contains(scoped, _SIG_CONTROLLED):
        return LoadBearingVerdict(component, LB_CONTRIBUTING, scoped[:200])
    # 来源文档明确：没做隔离对照就是 not established，不靠篇幅推断
    return LoadBearingVerdict(component, LB_NOT_ESTABLISHED, "")


def build_deep_reading_report(
    body: str,
    components: list[str] | None = None,
) -> DeepReadingReport:
    """从论文正文构造深读检查报告。

    args:
        body: 论文正文/证据原文（模块不改写它）
        components: 需要判断承重的组件名列表；为空则跳过承重部分
    """
    body = body or ""
    reconstruction = tuple(
        CheckItem(
            name=name,
            status="reported" if _contains(body, _RECON_SIGNALS.get(name, ())) else "not_reported",
            evidence=(
                _snippet(body, _RECON_SIGNALS[name][0])
                if _contains(body, _RECON_SIGNALS.get(name, ())) else ""
            ),
        )
        for name in _RECONSTRUCTION_ITEMS
    )

    bearing = tuple(judge_load_bearing(c, body) for c in (components or []))

    formula_checks = tuple(
        CheckItem(name=name, status="reported" if _contains(body, sigs) else "not_reported")
        for name, sigs in (
            ("symbol_definition", _SIG_SYMBOL),
            ("unit_or_meaning", _SIG_UNIT),
            ("worked_micro_example", _SIG_EXAMPLE),
        )
    )

    # 六段交付位，只给槽位名，不代写内容（避免 AI 味）
    deliverable_slots = (
        "what_the_paper_claims_plainly",
        "reconstruction_path_failure_bet_evidence",
        "load_bearing_judgments_with_citations",
        "worked_micro_examples_for_key_formulas",
        "evidence_boundary_from_evidence_boundary_module",
        "takeaways_and_open_questions",
    )

    return DeepReadingReport(
        reconstruction=reconstruction,
        load_bearing=bearing,
        formula_checks=formula_checks,
        deliverable_slots=deliverable_slots,
    )


# 重建清单各项的命中信号，与 _RECONSTRUCTION_ITEMS 一一对应
_RECON_SIGNALS: dict[str, tuple[str, ...]] = {
    "prior_state_and_break": (
        "state of the art", "prior work", "previous methods", "existing approaches",
        "现有方法", "此前", "先前", "已有研究",
    ),
    "headline_claim": (
        "we propose", "our contribution", "the main result", "we show",
        "本文提出", "主要贡献", "核心结果", "我们证明",
    ),
    "what_was_given_up": (
        "limitation", "trade-off", "at the cost of", "sacrific", "we assume",
        "局限", "代价", "权衡", "假设",
    ),
    "forced_choices": (
        " necessitated", "forced by", "due to the constraint", "we had to",
        "受限于", "被迫", "由于约束",
    ),
    "falsification_test": (
        "to test whether", "falsif", "we verify", "we validate", "ablation",
        "验证", "证伪", "检验", "消融",
    ),
    "hyperparameter_artifact": (
        "sensitivity", "hyperparameter", "robust to", "different settings",
        "超参", "敏感性", "鲁棒", "不同设置",
    ),
}
