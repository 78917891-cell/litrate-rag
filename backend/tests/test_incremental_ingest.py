"""增量入库与轻量缓存：内容哈希去重 + 解析结果缓存。

这两条是"重复上传同一篇论文秒级完成"的底层保证，
也是答辩现场反复演示同一份 PDF 时不重复烧显存的关键。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.repositories.db import Database
from app.repositories.paper_repo import PaperRepository
from app.services.cache import sha256_bytes, sha256_text


@pytest.fixture()
def repo(tmp_path: Path) -> PaperRepository:
    return PaperRepository(Database(tmp_path / "p.db"))


class TestContentHash:
    def test_same_bytes_same_hash(self):
        assert sha256_bytes(b"hello pdf") == sha256_bytes(b"hello pdf")

    def test_different_bytes_different_hash(self):
        assert sha256_bytes(b"a") != sha256_bytes(b"b")

    def test_hash_is_64_hex(self):
        h = sha256_bytes(b"x")
        assert len(h) == 64
        assert all(c in "0123456789abcdef" for c in h)

    def test_text_hash_matches_bytes_hash(self):
        assert sha256_text("论文") == sha256_bytes("论文".encode("utf-8"))


class TestFindByHash:
    def test_missing_hash_returns_none(self, repo: PaperRepository):
        assert repo.find_by_hash("") is None

    def test_unknown_hash_returns_none(self, repo: PaperRepository):
        assert repo.find_by_hash("deadbeef") is None

    def test_duplicate_upload_finds_existing_paper(self, repo: PaperRepository):
        """同内容第二次上传应能查到已有论文，从而走 reused 短路。"""
        h = sha256_bytes(b"same-content")
        repo.create("p1", "Paper One", "/tmp/p1.pdf", h)
        # 模拟入库完成（真实链路由 ingestion 服务推进状态）
        repo.db.execute("UPDATE papers SET status='ready' WHERE paper_id='p1'")

        found = repo.find_by_hash(h)
        assert found is not None
        assert found.paper_id == "p1"
        assert found.status == "ready"

    def test_hash_of_other_content_not_found(self, repo: PaperRepository):
        repo.create("p1", "Paper One", "/tmp/p1.pdf", sha256_bytes(b"aaa"))
        assert repo.find_by_hash(sha256_bytes(b"bbb")) is None
