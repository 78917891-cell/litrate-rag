"""免检索意图判断（借鉴 OpenViking IntentAnalyzer 的「0 个查询」分支）。

OpenViking 的 `search()` 在意图分析产出 0 个 TypedQuery 时，直接跳过检索：
闲聊、问候、元问题不需要碰向量库。Literag 此前对**所有**输入都跑
embedding + BM25 + 精排，连「你好」都要烧一遍算力。

本模块是纯规则的保守实现：
- 只有**明确**的问候 / 致谢 / 元问题才判免检索；
- 只要问题里出现任何学术信号（论文、图表、公式、数字、问号式追问、领域词），
  一律判为需要检索——宁可多检一次，也不能把真问题挡在检索之外；
- 与 `REFUSAL_GATE`（有检索但无证据 → 拒答）严格区分：
  免检索是「这问题本就不需要文献」，拒答是「查了但查不到」。

纯函数、无 IO、无模型，stub 降级模式同样可用。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

NO_RETRIEVE_VERSION = "no-retrieve-v1"

# 整句匹配：这些输入本身就是问候/致谢/能力询问，不含任何检索意图
_EXACT_RE = re.compile(
    r"^(?:"
    r"你好|您好|hi|hello|hey|嗨|哈喽|早上好|下午好|晚上好|good\s*(?:morning|afternoon|evening)"
    r"|谢谢|感谢|thanks|thank\s*you|多谢|辛苦了"
    r"|你是谁|你叫什么|what\s+are\s+you|who\s+are\s+you"
    r"|你能做什么|你可以做什么|你有什么功能|what\s+can\s+you\s+do|help|帮助"
    r"|再见|拜拜|bye|goodbye"
    r")[\s!！。.~～]*$",
    re.I,
)

# 学术信号：命中任意一个就强制走检索，哪怕同时含问候词
_ACADEMIC_RE = re.compile(
    r"论文|文献|文章|摘要|方法|模型|实验|消融|数据集|指标|结果|结论|章节|附录|"
    r"figure|fig\.?|table|tab\.?|equation|eq\.?|section|appendix|"
    r"图|表|公式|节|页|\d|？|\?|mIoU|attention|transformer|backbone| ablation",
    re.I,
)


@dataclass(frozen=True)
class RetrievalDecision:
    need_retrieve: bool = True
    reason: str = ""
    version: str = NO_RETRIEVE_VERSION

    @property
    def skip(self) -> bool:
        return not self.need_retrieve


def decide_retrieval(question: str, *, enabled: bool = True, history_len: int = 0) -> RetrievalDecision:
    """判断是否真的需要检索。

    `history_len` 仅用于保守策略：有对话历史时，一句「谢谢」「那它呢」可能依赖
    上文，因此历史非空时不判免检索（交给 query_rewrite 做指代消解）。
    """
    q = (question or "").strip()
    if not enabled or not q:
        return RetrievalDecision()
    if history_len > 0:
        return RetrievalDecision()
    if _ACADEMIC_RE.search(q):
        return RetrievalDecision()
    if _EXACT_RE.match(q):
        return RetrievalDecision(need_retrieve=False, reason=f"问候/致谢/元问题，无需检索（{NO_RETRIEVE_VERSION}）")
    return RetrievalDecision()


DIRECT_ANSWER = (
    "这是一句问候或关于我能力的询问，不需要检索论文。\n\n"
    "我是 Literag —— 面向研究生精读学术文献的多模态 RAG 助手。请上传论文后提问，"
    "我会基于论文原文、图表与公式作答，并给出论文/页码/图号引用；证据不足时我会明确说明，不会编造。"
)


__all__ = [
    "NO_RETRIEVE_VERSION",
    "RetrievalDecision",
    "decide_retrieval",
    "DIRECT_ANSWER",
]
