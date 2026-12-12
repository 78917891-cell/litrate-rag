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

# 保留给「索引身份元数据」的点 ID：一个固定 UUID，不与任何 uuid5(chunk_id) 冲突
# （uuid5 的输出取决于命名空间与输入，命中这个硬编码值的概率可忽略，且 search 会过滤它）。
META_POINT_ID = "00000000-0000-0000-0000-000000000001"
META_KEY = "_embedding_identity"
# 同一个元数据点里附带检索配置快照（RAGatouille from_index 思路），版本化对比用
MANIFEST_KEY = "_retrieval_config"


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(UUID_NAMESPACE, chunk_id))


class VectorStore(ABC):
    name: str = "unknown"
    # 由容器注入的 embedding 身份；写入/校验集合时带上，防止异模型向量混用
    identity: str | None = None

    def bind_identity(self, identity: str) -> None:
        self.identity = identity

    @abstractmethod
    def ensure_collection(
        self, dim: int, identity: str | None = None, manifest: dict | None = None
    ) -> None: ...

    def read_manifest(self) -> dict | None:
        """读取随索引持久化的检索配置快照；默认无快照。"""
        return None

    def write_manifest(self, manifest: dict) -> None:
        """写入配置快照；默认无操作（内存库子类会覆写）。"""
        return None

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

    def close(self) -> None:
        """释放底层连接；默认无操作，内存实现与测试替身无需覆写。"""
        return None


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

    def ensure_collection(
        self, dim: int, identity: str | None = None, manifest: dict | None = None
    ) -> None:
        """确保集合就绪，并在给出 identity 时校验向量空间身份。

        借鉴 DeepTutor：embedding 的 model/dim/endpoint 必须绑定索引。
        维度相同但模型不同的向量空间不兼容，继续查旧集合会静默返回错误结果——
        因此身份不一致时重建集合（与维度不一致同等对待）。

        identity 为 None 时保持旧行为：只校验维度，向后兼容已有调用与测试。
        """
        qm = self._qm
        exists = self.client.collection_exists(self.collection)
        if exists:
            info = self.client.get_collection(self.collection)
            current = info.config.params.vectors
            current_dim = getattr(current, "size", None) or dim
            stored_identity = self._read_identity()
            mismatch_dim = current_dim != dim
            # 旧索引没有身份元数据：不误删数据，补写当前身份即可
            mismatch_identity = bool(identity and stored_identity and stored_identity != identity)
            if mismatch_dim or mismatch_identity:
                logger.warning("vector_collection_mismatch", extra={"extra_fields": {
                    "collection": self.collection,
                    "dim_from": current_dim, "dim_to": dim,
                    "identity_from": stored_identity, "identity_to": identity,
                    "reason": "dim" if mismatch_dim else "embedding_identity"}})
                self.client.delete_collection(self.collection)
                exists = False
        if not exists:
            self.client.create_collection(
                self.collection,
                vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE),
            )
        self._dim = dim
        if identity or manifest is not None:
            self._write_identity(identity or "", dim, manifest)

    def _meta_payload(self) -> dict:
        try:
            pts = self.client.retrieve(self.collection, ids=[META_POINT_ID], with_payload=True)
            if not pts:
                return {}
            return dict(pts[0].payload or {})
        except Exception:  # noqa: BLE001 - 元数据缺失按旧索引处理
            return {}

    def _read_identity(self) -> str | None:
        """读取索引身份元数据点；不存在返回 None（旧索引）。"""
        value = self._meta_payload().get(META_KEY)
        return str(value) if value else None

    def read_manifest(self) -> dict | None:
        value = self._meta_payload().get(MANIFEST_KEY)
        return value if isinstance(value, dict) else None

    def write_manifest(self, manifest: dict) -> None:
        payload = self._meta_payload()
        payload[MANIFEST_KEY] = manifest
        payload["_meta"] = True
        dim = self._dim
        if not dim:
            info = self.client.get_collection(self.collection)
            dim = int(getattr(info.config.params.vectors, "size", 0)) or 1024
        self.client.upsert(
            self.collection,
            points=[self._qm.PointStruct(
                id=META_POINT_ID, vector=[0.0] * dim, payload=payload,
            )],
            wait=True,
        )

    def _write_identity(self, identity: str, dim: int, manifest: dict | None = None) -> None:
        qm = self._qm
        payload = self._meta_payload()
        if identity:
            payload[META_KEY] = identity
        if manifest is not None:
            payload[MANIFEST_KEY] = manifest
        payload["_meta"] = True
        self.client.upsert(
            self.collection,
            points=[qm.PointStruct(
                id=META_POINT_ID,
                vector=[0.0] * dim,
                payload=payload,
            )],
            wait=True,
        )

    def upsert(self, items: Sequence[tuple[str, list[float], dict[str, Any]]], *, dim: int) -> None:
        if not items:
            return
        self.ensure_collection(dim, self.identity)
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
            # 多取一个：身份元数据点占用一个名额，不能让它挤掉真实证据
            points = self._query(vector, top_k + 1, flt)
        except Exception as exc:  # noqa: BLE001 - 向量库异常统一降级
            logger.warning("qdrant_search_failed", extra={"extra_fields": {"error": str(exc)}})
            return []
        out: list[tuple[str, float]] = []
        for p in points:
            payload = p.payload or {}
            if payload.get("_meta"):  # 跳过索引身份元数据点，绝不作为证据返回
                continue
            cid = payload.get("chunk_id")
            if cid:
                out.append((str(cid), float(p.score)))
        return out[:top_k]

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
        total = int(self.client.count(self.collection, exact=False).count)
        # 身份元数据点不是业务文档，不能让健康页/CLI 多报一篇
        return max(0, total - 1) if self._read_identity() else total

    def close(self) -> None:
        # local 模式持有文件锁。交给解释器析构时，qdrant-client 会在模块已拆毁
        # 的阶段调 portalocker，向 stderr 抛 "import of typing halted" 噪声；
        # 服务关闭时显式释放锁即可避免，实测不影响任何检索结果。
        self.client.close()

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
        self._data_identity: str | None = None  # 已写入向量所用的身份
        self._manifest: dict | None = None

    def read_manifest(self) -> dict | None:
        return self._manifest

    def write_manifest(self, manifest: dict) -> None:
        self._manifest = manifest

    def ensure_collection(
        self, dim: int, identity: str | None = None, manifest: dict | None = None
    ) -> None:
        # 身份变化或维度变化时清空内存库（进程内不会跨模型复用，但保持一致语义）。
        # 必须拿 _data_identity（上次写入时的身份）比对，而不是 self.identity——
        # 后者会被 bind_identity 提前改写，用它比对等于自己比自己，检测不到变化。
        if self._vectors and (
            self._dim != dim
            or (identity and self._data_identity and identity != self._data_identity)
        ):
            self._vectors.clear()
            self._payloads.clear()
            self._data_identity = None
        if identity:
            self.identity = identity
        # 记录本次写入所用的身份（upsert 紧跟其后写入，这里先记下）
        if identity and not self._data_identity:
            self._data_identity = identity
        if manifest is not None:
            self._manifest = manifest
        self._dim = dim

    def upsert(self, items: Sequence[tuple[str, list[float], dict[str, Any]]], *, dim: int) -> None:
        if not items:
            return
        self.ensure_collection(dim, self.identity)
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


def build_vector_store(
    settings, identity: str | None = None, manifest: dict | None = None
) -> VectorStore:
    """按配置构建向量仓储，失败自动降级。

    identity 为 embedding 空间身份（来自 embedder.identity()），绑定后集合会在
    模型身份变化时重建，避免异模型向量混用导致检索静默失效。
    manifest 是检索配置快照，随索引落盘；配置漂移只告警，绝不因此删数据。
    """
    mode = settings.QDRANT_MODE
    if mode == "memory":
        store = MemoryStore()
        store.bind_identity(identity or "")
        if manifest is not None:
            store.write_manifest(manifest)
        return store
    try:
        if mode == "server" and settings.QDRANT_URL:
            store = QdrantStore(url=settings.QDRANT_URL)
        else:
            store = QdrantStore(path=str(settings.qdrant_path))
        store.bind_identity(identity or "")
        store.ensure_collection(settings.EMBED_DIM, store.identity, manifest)
        return store
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "vector_store_fallback",
            extra={"extra_fields": {"reason": str(exc), "fallback": "memory"}},
        )
        fallback = MemoryStore()
        fallback.bind_identity(identity or "")
        if manifest is not None:
            fallback.write_manifest(manifest)
        return fallback


__all__ = ["VectorStore", "QdrantStore", "MemoryStore", "build_vector_store"]
