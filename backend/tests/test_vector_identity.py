"""向量集合的 embedding 身份绑定契约测试。

借鉴 DeepTutor：索引必须记录产出它的 embedding 身份（provider/model/dim）。
同维度不同模型的向量空间不兼容，若只看维度会静默查错——这是真实隐患。

用轻量假 Qdrant client 测试，不依赖 qdrant-client 是否安装。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.adapters.embedding import HashEmbedder
from app.repositories.vector_repo import (
    META_KEY,
    META_POINT_ID,
    MemoryStore,
    QdrantStore,
)


class _FakeCollectionInfo:
    def __init__(self, dim: int):
        self.config = SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=dim)))


class _FakeQdrantClient:
    """只实现 QdrantStore 用到的那几个方法。"""

    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.exists = False
        self.points: dict[str, object] = {}
        self.delete_calls = 0
        self.close_calls = 0

    def collection_exists(self, name):
        return self.exists

    def get_collection(self, name):
        return _FakeCollectionInfo(self.dim)

    def create_collection(self, name, vectors_config):
        self.exists = True
        self.points = {}

    def delete_collection(self, name):
        self.exists = False
        self.points = {}
        self.delete_calls += 1

    def retrieve(self, name, ids, with_payload):
        out = []
        for pid in ids:
            if pid in self.points:
                out.append(SimpleNamespace(payload=self.points[pid]))
        return out

    def upsert(self, name, points, wait):
        for p in points:
            self.points[str(p.id)] = p.payload

    def count(self, name, exact):
        return SimpleNamespace(count=len(self.points))

    def close(self):
        self.close_calls += 1


def _store(client: _FakeQdrantClient) -> QdrantStore:
    # 绕过 __init__ 里的 qdrant_client import，直接装配
    store = object.__new__(QdrantStore)
    store.collection = "test"
    store._dim = None
    store._qm = SimpleNamespace(
        VectorParams=lambda **kw: kw,
        Distance=SimpleNamespace(COSINE="Cosine"),
        PointStruct=lambda **kw: SimpleNamespace(**kw),
    )
    store.client = client
    return store


def _install_qm():
    """QdrantStore._write_identity 需要 self._qm.PointStruct。"""
    return SimpleNamespace(
        VectorParams=lambda **kw: kw,
        Distance=SimpleNamespace(COSINE="Cosine"),
        PointStruct=lambda **kw: SimpleNamespace(**kw),
    )


def test_identity_includes_provider_and_dim():
    ident = HashEmbedder(1024).identity()
    assert ident.startswith("hash:")
    assert ident.endswith(":1024")


def test_new_collection_writes_identity_meta_point():
    client = _FakeQdrantClient()
    store = _store(client)
    store.bind_identity("hash::1024")
    store.ensure_collection(1024, store.identity)

    assert client.exists
    # 身份元数据点已写入
    assert META_POINT_ID in client.points
    assert client.points[META_POINT_ID][META_KEY] == "hash::1024"


def test_same_dim_different_identity_rebuilds_collection():
    """核心回归：维度相同但模型不同，必须重建，否则检索静默失效。"""
    client = _FakeQdrantClient(dim=1024)
    store = _store(client)
    store.bind_identity("bge_m3:BAAI/bge-m3:1024")
    store.ensure_collection(1024, store.identity)
    assert client.delete_calls == 0

    # 换成另一个 1024 维模型：身份不同 → 重建
    store.bind_identity("hash::1024")
    store.ensure_collection(1024, store.identity)

    assert client.delete_calls == 1, "同维度换模型却没有重建集合"
    assert client.points[META_POINT_ID][META_KEY] == "hash::1024"


def test_same_identity_no_rebuild():
    client = _FakeQdrantClient(dim=1024)
    store = _store(client)
    store.bind_identity("hash::1024")
    store.ensure_collection(1024, store.identity)
    store.ensure_collection(1024, store.identity)  # 重复调用

    assert client.delete_calls == 0


def test_legacy_index_without_meta_is_adopted_not_deleted():
    """旧索引没有身份元数据：不误删用户数据，补写当前身份。"""
    client = _FakeQdrantClient(dim=1024)
    client.exists = True
    # 模拟旧索引里已有一个真实 chunk（无身份点）
    client.points["some-chunk-point"] = {"chunk_id": "c1", "paper_id": "p1"}
    store = _store(client)
    store.bind_identity("bge_m3:BAAI/bge-m3:1024")

    store.ensure_collection(1024, store.identity)

    assert client.delete_calls == 0
    assert "some-chunk-point" in client.points, "旧数据不应被误删"
    assert client.points[META_POINT_ID][META_KEY] == "bge_m3:BAAI/bge-m3:1024"


def test_dim_mismatch_still_rebuilds():
    client = _FakeQdrantClient(dim=512)
    client.exists = True
    store = _store(client)
    store.bind_identity("hash::1024")
    store.ensure_collection(1024, store.identity)
    assert client.delete_calls == 1


def test_search_ignores_meta_point_without_losing_top_k():
    client = _FakeQdrantClient()
    store = _store(client)
    seen: dict[str, int] = {}

    def _fake_query(vector, limit, flt):
        seen["limit"] = limit
        return [
            SimpleNamespace(payload={"_meta": True, META_KEY: "hash::1024"}, score=1.0),
            SimpleNamespace(payload={"chunk_id": "c1", "paper_id": "p1"}, score=0.9),
            SimpleNamespace(payload={"chunk_id": "c2", "paper_id": "p1"}, score=0.8),
        ]

    store._collection_ready = lambda: True
    store._query = _fake_query

    assert store.search([1.0], 2) == [("c1", 0.9), ("c2", 0.8)]
    assert seen["limit"] == 3, "身份元数据点不能挤掉一个真实召回名额"


def test_count_excludes_identity_meta_point():
    client = _FakeQdrantClient()
    store = _store(client)
    store.bind_identity("hash::1024")
    store.ensure_collection(1024, store.identity)
    client.points["chunk-1"] = {"chunk_id": "c1", "paper_id": "p1"}

    assert client.count("test", exact=False).count == 2  # 1 真实 + 1 元数据
    assert store.count() == 1


def test_manifest_is_persisted_alongside_embedding_identity():
    client = _FakeQdrantClient()
    store = _store(client)
    store.bind_identity("hash::1024")
    manifest = {"version": 1, "identity": "hash::1024", "values": {"RERANK_TOP_K": 6}}
    store.ensure_collection(1024, store.identity, manifest)

    assert store.read_manifest() == manifest
    assert client.points[META_POINT_ID][META_KEY] == "hash::1024"
    assert client.points[META_POINT_ID]["_meta"] is True

    # 单独覆写配置快照不应把 embedding 身份弄丢
    manifest2 = {**manifest, "values": {"RERANK_TOP_K": 10}}
    store.write_manifest(manifest2)
    assert store.read_manifest() == manifest2
    assert store._read_identity() == "hash::1024"


def test_close_releases_qdrant_client_and_is_noop_for_memory():
    """服务退出时显式释放文件锁，避免 qdrant-client 在模块拆毁阶段报 stderr 噪声。"""
    client = _FakeQdrantClient()
    store = _store(client)

    store.close()

    assert client.close_calls == 1
    # 内存实现与测试替身无需实现 close
    assert MemoryStore().close() is None


def test_fallback_store_keeps_embedding_identity(monkeypatch):
    from app.repositories import vector_repo

    class _Settings:
        QDRANT_MODE = "local"
        QDRANT_URL = None
        EMBED_DIM = 2

        @property
        def qdrant_path(self):
            return "unused"

    def _boom(**kwargs):
        raise RuntimeError("qdrant unavailable")

    monkeypatch.setattr(vector_repo, "QdrantStore", _boom)
    store = vector_repo.build_vector_store(_Settings(), "hash::2")

    assert store.name == "memory"
    assert store.identity == "hash::2"


def test_memory_store_bind_identity():
    ms = MemoryStore()
    ms.bind_identity("hash::1024")
    ms.upsert([("c1", [1.0, 0.0], {"paper_id": "p1"})], dim=2)
    assert ms.count() == 1

    # 换身份后 upsert 应清空
    ms.bind_identity("bge_m3::1024")
    ms.upsert([("c2", [0.0, 1.0], {"paper_id": "p1"})], dim=2)
    assert ms.count() == 1
    assert ms.search([1.0, 0.0], 5)[0][0] == "c2"
