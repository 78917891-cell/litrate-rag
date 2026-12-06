"""查询规划：意图识别 + 子查询分解 + 自适应 topK。

纯函数模块，无 IO —— 便于单测，也让"自适应检索策略"这件事可被证据检验。

设计动机（评测实测）：固定 topK 是双输——
简单单篇问答给太大 topK 会引入噪声、白烧 token；
跨论文对比给太小则另一篇论文的证据根本进不了候选（评测里 X 题全军覆没的根因之一）。
"""
from __future__ import annotations

import re

# 跨论文对比 / 综述类：需要扩大召回并按篇均衡
CROSS_PAPER_PATTERNS = (
    r"对比|比较|相比|相较|优劣|哪个.{0,6}更|哪个更|共同点|差异|区别",
    r"两者|二者|各自",
    r"\bvs\.?\b|versus|compare|comparison|differ|difference",
    r"advance|advantage|better than|survey|综述",
)

# 复杂单篇问题：解释 / 消融 / 机理，需要稍多证据支撑
COMPLEX_PATTERNS = (
    r"为什么|原因|reason|\bwhy\b",
    r"消融|ablation",
    r"如何|怎么|怎样|\bhow\b",
    r"全面|详细|完整|系统|overall|comprehensive|in detail",
    r"总结|summar|梳理|概括|cover",
)

INTENT_SIMPLE = "simple"
INTENT_COMPLEX = "complex"
INTENT_CROSS = "cross_paper"


def classify_intent(question: str) -> str:
    """把问题分成 simple / complex / cross_paper 三档。

    cross_paper 优先判定：它同时影响召回深度与多篇均衡策略，是最关键的一档。
    """
    q = (question or "").lower()
    if any(re.search(p, q) for p in CROSS_PAPER_PATTERNS):
        return INTENT_CROSS
    if any(re.search(p, q) for p in COMPLEX_PATTERNS):
        return INTENT_COMPLEX
    return INTENT_SIMPLE


def plan_sub_queries(question: str, paper_titles: list[str]) -> list[str]:
    """跨论文对比类问题按篇拆解，逐篇取证后再横向比较。

    非跨论文问题返回空列表（不制造无意义的子查询）。
    """
    if classify_intent(question) != INTENT_CROSS:
        return []
    titles = [t.strip() for t in paper_titles if t and t.strip()]
    if len(titles) < 2:
        return []
    return [f"{question.strip()}（针对论文《{t}》）" for t in titles]


def adaptive_top_k(intent: str, base: int = 6) -> int:
    """按意图给召回深度：简单问答收窄降噪提速，跨论文对比加深保覆盖。"""
    table = {
        INTENT_SIMPLE: max(3, base - 2),
        INTENT_COMPLEX: base,
        INTENT_CROSS: base + 4,
    }
    return table.get(intent, base)


def adaptive_evidence_budget(intent: str, base: int = 3200) -> int:
    """按意图给证据 token 预算：跨论文对比需要容纳多篇证据，预算相应放宽。"""
    table = {
        INTENT_SIMPLE: int(base * 0.75),
        INTENT_COMPLEX: base,
        INTENT_CROSS: int(base * 1.4),
    }
    return table.get(intent, base)


# 多查询扩展：按查询命中的概念维度生成互补检索视角（借鉴 Multi-Query Retrieval）。
# 纯规则、无 LLM：降级模式同样可用；每个视角是「原问题 + 一个概念聚焦词」，
# 目的是从同一批语料里捞出不同侧面的证据，再用 RRF 合并去重。
_ASPECT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"方法|如何|怎么|架构|模块|method|approach|how", "method architecture"),
    (r"实验|指标|性能|效果|精度|消融|experiment|metric|result", "experiment results metric"),
    (r"损失|公式|符号|loss|formula|equation", "loss formula definition"),
    (r"贡献|创新|贡献点|novel|contribution", "contribution novelty"),
    (r"局限|缺点|不足|问题|limitation|weakness", "limitation weakness"),
)


def multi_query_views(question: str, intent: str) -> list[str]:
    """生成互补检索视角；简单问题返回空列表（不额外花钱买噪声）。

    返回里不含原问题本身——原问题永远由主检索路径覆盖，这里只补「侧面」。
    最多返回 2 个视角：覆盖再广也要控制 embed 次数与噪声。
    """
    if intent == INTENT_SIMPLE:
        return []
    q = (question or "").lower()
    views: list[str] = []
    for pattern, focus in _ASPECT_PATTERNS:
        if re.search(pattern, q):
            views.append(f"{question.strip()} {focus}")
        if len(views) >= 2:
            break
    return views


__all__ = [
    "classify_intent",
    "plan_sub_queries",
    "adaptive_top_k",
    "adaptive_evidence_budget",
    "multi_query_views",
    "INTENT_SIMPLE",
    "INTENT_COMPLEX",
    "INTENT_CROSS",
]
