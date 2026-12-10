"""Retrieval with Feedback Loop：从近期差评中提炼可复用的检索词。

借鉴 RAG_Techniques 的反馈闭环，但刻意做成「只读、弱信号、可衰减」：
- 只读 bad case，不改反馈库，不引入新表；
- 至少 2 条相似差评共同支持同一个词才启用，避免单条反馈永久污染检索；
- 只看最近 N 天，过期反馈自然失效；
- 复用词只追加到 BM25 查询，不改 dense 查询，避免改变用户问题的语义向量；
- 容器没有 feedback 仓储时（最小测试容器 / CLI）直接返回空信号，链路不中断。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.repositories.bm25_repo import tokenize

# 错误类型 → 稳定的检索提示词。只有被多条相似差评共同命中时才会进入查询。
ERROR_TYPE_HINTS: dict[str, str] = {
    "figure": "figure 图 插图 caption",
    "metric": "metric 指标 数值 mIoU",
    "citation": "citation 引用 来源 出处",
    "hallucination": "evidence 证据 原文 依据",
    "other": "",
}

WINDOW_DAYS = 30
MIN_SUPPORT = 2
MAX_TERMS = 3
MAX_BAD_CASES = 100
MIN_QUERY_OVERLAP = 1

# BM25 的中文 bigram 会产出「什么 / 怎么」这类疑问词，不能拿来判断问题是否相似，
# 更不能作为反馈扩展词——否则所有问题都会被泛化词连在一起。
_GENERIC_TERMS = {
    "什么", "怎么", "如何", "为何", "为什么", "哪些", "哪个", "多少",
    "是否", "请问", "这个", "那个", "说明", "明了", "了什", "是什",
}


def _content_terms(text: str) -> set[str]:
    """复用 BM25 分词口径（中英混合、中文 unigram+bigram），过滤过短与泛化噪声。"""
    out: set[str] = set()
    for tok in tokenize(text or ""):
        if len(tok) >= 2 and tok.lower() not in _GENERIC_TERMS:
            out.add(tok.lower())
    return out


def _parse_created_at(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def collect_feedback_terms(
    feedback_repo,
    query: str,
    *,
    window_days: int = WINDOW_DAYS,
    min_support: int = MIN_SUPPORT,
    max_terms: int = MAX_TERMS,
    limit: int = MAX_BAD_CASES,
    now: datetime | None = None,
) -> tuple[list[str], dict]:
    """返回 (可复用检索词, 统计信息)。

    统计信息包含扫描条数、相似问题条数，以及每个词的独立反馈支持数，
    调用方可直接写进 StageInfo / trace，保证「反馈怎么进了检索」可解释。
    """
    meta: dict = {"scanned": 0, "similar": 0, "support": {}}
    if feedback_repo is None or max_terms <= 0:
        return [], meta

    try:
        rows = feedback_repo.list_recent(limit=limit, rating="down") or []
    except Exception:  # noqa: BLE001 - 反馈是增强信号，任何异常都不能打断检索
        return [], meta

    q_terms = _content_terms(query)
    if not q_terms:
        return [], meta

    now = now or datetime.now(timezone.utc)
    cutoff = timedelta(days=max(0, window_days))
    support: dict[str, set[str]] = defaultdict(set)
    similar = 0

    for row in rows:
        created = _parse_created_at(str(row.get("created_at") or ""))
        if created is not None and now - created > cutoff:
            continue
        meta["scanned"] += 1

        row_q = _content_terms(str(row.get("question") or ""))
        if len(row_q & q_terms) < MIN_QUERY_OVERLAP:
            continue  # 只复用相似问题的反馈，避免全局污染
        similar += 1

        extras = _content_terms(str(row.get("comment") or ""))
        error_type = str(row.get("error_type") or "")
        extras |= _content_terms(ERROR_TYPE_HINTS.get(error_type, ""))
        extras -= q_terms  # 查询里已有的词不再追加

        feedback_id = str(row.get("feedback_id") or f"row-{similar}")
        for term in extras:
            support[term].add(feedback_id)

    needed = max(1, min_support)
    ranked = [(term, len(ids)) for term, ids in support.items() if len(ids) >= needed]
    ranked.sort(key=lambda x: (-x[1], x[0]))  # 先支持数，再按词稳定排序

    meta["similar"] = similar
    meta["support"] = {term: n for term, n in ranked}
    return [term for term, _ in ranked[:max_terms]], meta


__all__ = ["collect_feedback_terms", "ERROR_TYPE_HINTS"]
