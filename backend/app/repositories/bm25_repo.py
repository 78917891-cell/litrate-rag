"""BM25 稀疏索引。

稠密向量擅长语义相似，专业术语 / 指标名 / 图号这类"精确串"靠 BM25 兜底。
自研轻量实现（含中文 bigram 分词），不引入重型依赖，可在服务启动时从 SQLite 重建。
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

_TOKEN_RE = re.compile(
    r"[\u4e00-\u9fff]+"  # 中文串
    r"|[A-Za-z][A-Za-z0-9\-_]*"  # 英文词
    r"|\d+(?:\.\d+)?%?"  # 数字/百分数
)

_STOPWORDS = {
    "the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "with", "is", "are",
    "we", "our", "this", "that", "it", "as", "by", "be", "can", "from", "at", "which",
    "的", "了", "和", "是", "在", "我们", "这", "那", "与", "及其", "以及", "请", "什么",
}


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text.lower()):
        if raw in _STOPWORDS:
            continue
        if "\u4e00" <= raw[0] <= "\u9fff":
            # 中文：unigram + bigram，兼顾"注意力"与"注意力机制"
            tokens.extend(raw[i] for i in range(len(raw)))
            tokens.extend(raw[i : i + 2] for i in range(len(raw) - 1))
        else:
            tokens.append(raw)
    return tokens


class BM25Index:
    """Okapi BM25。"""

    K1 = 1.5
    B = 0.75

    def __init__(self) -> None:
        self._docs: dict[str, list[str]] = {}
        self._doc_len: dict[str, int] = {}
        self._tf: dict[str, dict[str, int]] = {}
        self._df: dict[str, int] = defaultdict(int)
        self._avg_len = 0.0
        self._paper_of: dict[str, str] = {}

    # ---------------------------------------------------------------- 构建
    def rebuild(self, docs: list[tuple[str, str, str]]) -> None:
        """docs: [(chunk_id, text, paper_id)] 全量重建。"""
        self._docs.clear()
        self._doc_len.clear()
        self._tf.clear()
        self._df.clear()
        self._paper_of.clear()

        total = 0
        for chunk_id, text, paper_id in docs:
            toks = tokenize(text)
            if not toks:
                continue
            tf: dict[str, int] = defaultdict(int)
            for t in toks:
                tf[t] += 1
            self._docs[chunk_id] = toks
            self._doc_len[chunk_id] = len(toks)
            self._tf[chunk_id] = dict(tf)
            self._paper_of[chunk_id] = paper_id
            for t in tf:
                self._df[t] += 1
            total += len(toks)
        n = len(self._docs)
        self._avg_len = (total / n) if n else 0.0

    # ---------------------------------------------------------------- 检索
    def search(
        self, query: str, top_k: int, paper_ids: list[str] | None = None
    ) -> list[tuple[str, float]]:
        if not self._docs:
            return []
        q_tokens = tokenize(query)
        if not q_tokens:
            return []
        n = len(self._docs)
        scores: list[tuple[str, float]] = []
        for chunk_id, tf in self._tf.items():
            if paper_ids and self._paper_of.get(chunk_id) not in set(paper_ids):
                continue
            dl = self._doc_len[chunk_id] or 1
            score = 0.0
            for t in set(q_tokens):
                f = tf.get(t, 0)
                if f == 0:
                    continue
                df = self._df.get(t, 0)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                denom = f + self.K1 * (1 - self.B + self.B * dl / (self._avg_len or 1))
                score += idf * (f * (self.K1 + 1)) / denom
            if score > 0:
                scores.append((chunk_id, score))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def count(self) -> int:
        return len(self._docs)


__all__ = ["BM25Index", "tokenize"]
