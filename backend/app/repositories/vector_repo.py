"""稠密向量仓储。

优先使用 Qdrant（local 文件模式，无需 Docker）；不可用时自动回退内存实现，
保证管线在任何机器上都能跑通。
"""
from __future__ import annotations

import math
import uuid
from abc import ABC, abstractmethod
from typing import Any, Sequence

from app.core.logging import get_logger

logger = get_logger(__name__)

# Qdrant 要求 point id 必须是 UUID 或无符号整数，业务侧的 chunk_id 不能直接当 id 用，
# 这里用 uuid5 稳定派生，真实的 chunk_id 放在 payload 里带回来。
UUID_NAMESPACE = uuid.UUID("6f5b1e2a-0c1d-5e6f-8a9b-0c1d2e3f4a5b")


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(UUID_NAMESPACE, chunk_id))


class VectorStore(ABC):
    name: str = "unknown"

    @abstractmethod
    def ensure_collection(self, dim: int) -> None: ...

    @abstractmethod
    def upsert(
        self,
        items: Sequence[tuple[str, list[float], dict[str, Any]]],
        *,
        dim: int,
    ) -> None: ...

    @abstractmethod
    def search(
        self,
        vector: list[float],
        top_k: int,
        paper_ids: list[str] | None = None,
    ) -> list[tuple[str, float]]: ...

    @abstractmethod
    def delete_by_paper(self, paper_id: str) -> None: ...

    @abstractmethod
    def count(self) -> int: ...


class QdrantStore(VectorStore):
    name = "qdrant"

    def __init__(self, *, path: str | None = None, url: str | None = None, collection: str = "literag_chunks"):
        from qdrant_client import QdrantClient
        from qdrant_client import models as qm

        self._qm = qm
        if url:
            self.client = QdrantClient(url=url, timeout=30)
        else:
            self.client = QdrantClient(path=path)
        self.collection = collection
        self._dim: int | None = None

    def ensure_collection(self, dim: int) -> None:
        qm = self._qm
        exists = self.client.collection_exists(self.collection)
        if exists:
            info = self.client.get_collection(self.collection)
            current = info.config.params.vectors
            current_dim = getattr(current, "size", None) or dim
            if current_dim != dim:
                # 维度变化（换了 Embedding 模型）→ 重建集合
                logger.warning("vector_collection_dim_mismatch", extra={"extra_fields": {
                    "collection": self.collection, "from": current_dim, "to": dim}})
                self.client.delete_collection(self.collection)
                exists = False
        if not exists:
            self.client.create_collection(
                self.collection,
                vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE),
            )
        self._dim = dim

    def upsert(self, items: Sequence[tuple[str, list[float], dict[str, Any]]], *, dim: int) -> None:
        if not items:
            return
        self.ensure_collection(dim)
        qm = self._qm
        points = [
            qm.PointStruct(
                id=_point_id(cid),
                vector=vec,
                payload={**payload, "chunk_id": cid},
            )
            for cid, vec, payload in items
        ]
        for i in range(0, len(points), 256):
            self.client.upsert(self.collection, points=points[i : i + 256], wait=True)

    def search(
        self, vector: list[float], top_k: int, paper_ids: list[str] | None = None
    ) -> list[tuple[str, float]]:
        qm = self._qm
        if not self._collection_ready():
            return []
        flt = None
        if paper_ids:
            flt = qm.Filter(
                must=[qm.FieldCondition(key="paper_id", match=qm.MatchAny(any=paper_ids))]
            )
        try:
            points = self._query(vector, top_k, flt)
        except Exception as exc:  # noqa: BLE001 - 向量库异常统一降级
            logger.warning("qdrant_search_failed", extra={"extra_fields": {"error": str(exc)}})
            return []
        out: list[tuple[str, float]] = []
        for p in points:
            cid = (p.payload or {}).get("chunk_id")
            if cid:
                out.append((str(cid), float(p.score)))
        return out

    def _query(self, vector: list[float], top_k: int, flt) -> list:
        """兼容 qdrant-client 新旧两代 API。

        1.15+ 起旧的 search() 被移除，统一走 query_points()；
        对旧版本回退 search()，保证换环境不用改代码。
        """
        if hasattr(self.client, "query_points"):
            res = self.client.query_points(
                collection_name=self.collection,
                query=vector,
                query_filter=flt,
                limit=top_k,
                with_payload=True,
            )
            return list(res.points)
        return list(
            self.client.search(
                self.collection,
                query_vector=vector,
                limit=top_k,
                query_filter=flt,
                with_payload=True,
            )
        )

    def delete_by_paper(self, paper_id: str) -> None:
        qm = self._qm
        if not self._collection_ready():
            return
        self.client.delete(
            self.collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(
                    must=[qm.FieldCondition(key="paper_id", match=qm.MatchValue(value=paper_id))]
                )
            ),
            wait=True,
        )

    def count(self) -> int:
        if not self._collection_ready():
            return 0
        return int(self.client.count(self.collection, exact=False).count)

    def _collection_ready(self) -> bool:
        try:
            return bool(self.client.collection_exists(self.collection))
        except Exception:  # noqa: BLE001
            return False


class MemoryStore(VectorStore):
    """纯 Python 内存向量库：无第三方依赖，保证最小可用。"""

    name = "memory"

    def __init__(self) -> None:
        self._vectors: dict[str, list[float]] = {}
        self._payloads: dict[str, dict[str, Any]] = {}
        self._dim: int | None = None

    def ensure_collection(self, dim: int) -> None:
        if self._dim is not None and self._dim != dim and self._vectors:
            self._vectors.clear()
            self._payloads.clear()
        self._dim = dim

    def upsert(self, items: Sequence[tuple[str, list[float], dict[str, Any]]], *, dim: int) -> None:
        if not items:
            return
        self.ensure_collection(dim)
        for cid, vec, payload in items:
            self._vectors[cid] = vec
            self._payloads[cid] = payload

    def search(
        self, vector: list[float], top_k: int, paper_ids: list[str] | None = None
    ) -> list[tuple[str, float]]:
        allowed = set(paper_ids) if paper_ids else None
        scored: list[tuple[str, float]] = []
        for cid, vec in self._vectors.items():
            if allowed is not None and self._payloads.get(cid, {}).get("paper_id") not in allowed:
                continue
            scored.append((cid, _cosine(vector, vec)))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def delete_by_paper(self, paper_id: str) -> None:
        for cid, payload in list(self._payloads.items()):
            if payload.get("paper_id") == paper_id:
                self._vectors.pop(cid, None)
                self._payloads.pop(cid, None)

    def count(self) -> int:
        return len(self._vectors)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = na = nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def build_vector_store(settings) -> VectorStore:
    """按配置构建向量仓储，失败自动降级。"""
    mode = settings.QDRANT_MODE
    if mode == "memory":
        return MemoryStore()
    try:
        if mode == "server" and settings.QDRANT_URL:
            store = QdrantStore(url=settings.QDRANT_URL)
        else:
            store = QdrantStore(path=str(settings.qdrant_path))
        store.ensure_collection(settings.EMBED_DIM)
        return store
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "vector_store_fallback",
            extra={"extra_fields": {"reason": str(exc), "fallback": "memory"}},
        )
        return MemoryStore()


__all__ = ["VectorStore", "QdrantStore", "MemoryStore", "build_vector_store"]
