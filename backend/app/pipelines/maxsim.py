"""轻量 MaxSim 近似重排（借鉴 RAGatouille / ColBERT 的 late interaction）。

**不是 ColBERT**：这里没有逐 token 上下文向量，也没有压缩索引；只用现有分词器
产出的词面/字符 n-gram 特征做「每个查询词取与文档词的最大相似度，再求和」。
它捕捉的是 ColBERT 的机制形状，用于给精排补一路精确术语信号（mIoU / Swin-B /
Fig.3 这类词容易被纯语义向量稀释）。纯规则、无模型、无新依赖、可关闭。
"""
from __future__ import annotations

from app.repositories.bm25_repo import tokenize

MAXSIM_VERSION = "maxsim-lex-v1"
_ASCII_CHAR = set("abcdefghijklmnopqrstuvwxyz0123456789+-_/.")


def _char_ngrams(token: str, n: int = 3) -> set[str]:
    if len(token) < n:
        return {token} if token else set()
    return {token[i : i + n] for i in range(len(token) - n + 1)}


def _token_similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    # 中文 bigram / 短词只认精确命中，避免单字把无关文档抬高
    if len(a) < 3 or len(b) < 3 or not (a[0] in _ASCII_CHAR and b[0] in _ASCII_CHAR):
        return 0.0
    ga, gb = _char_ngrams(a), _char_ngrams(b)
    if not ga or not gb:
        return 0.0
    overlap = len(ga & gb)
    # 交集 / 较小集合：短术语（mIoU）对长词（miou-score）也能给出较高分
    return overlap / min(len(ga), len(gb))


def maxsim_score(query: str, document: str) -> float:
    """归一化 MaxSim：0~1，查询词越多不会让分数虚高。"""
    q_tokens = sorted(set(tokenize(query)))
    d_tokens = list(dict.fromkeys(tokenize(document)))
    if not q_tokens or not d_tokens:
        return 0.0
    total = 0.0
    for q in q_tokens:
        total += max(_token_similarity(q, d) for d in d_tokens)
    return total / len(q_tokens)


def blend_scores(
    rerank_scores: list[float], maxsim_scores: list[float], weight: float
) -> list[float]:
    """把两路分数归一化后融合；权重 0 时退回原始精排分。"""
    if not rerank_scores:
        return []
    if weight <= 0:
        return list(rerank_scores)
    lo, hi = min(rerank_scores), max(rerank_scores)
    span = hi - lo
    norm_rerank = [
        0.5 if span <= 1e-9 else (s - lo) / span
        for s in rerank_scores
    ]
    return [
        (1.0 - weight) * r + weight * m
        for r, m in zip(norm_rerank, maxsim_scores)
    ]


__all__ = ["MAXSIM_VERSION", "blend_scores", "maxsim_score"]
