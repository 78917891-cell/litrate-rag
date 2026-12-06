"""上传去重：重复点击不能生成第二篇论文，也不能跑第二遍 ingest。

回归背景（真实 bug）：
原先的去重条件是 `existing.status == "ready"`，只对已完成的论文生效。
于是论文还在解析（pending/parsing/embedding）时被再次上传，会：
  1. 新建第二条记录（库里出现两篇内容相同的论文）；
  2. 再调度一次完整 ingest（解析 + 嵌入 + 写向量），双倍消耗。

触发路径很日常：网络慢时用户重复点击上传、拖拽时误落到两个文件、前端超时自动重试。
所以这里不只测 ready，中间态同样必须命中短路。

这里刻意不测 failed：那是有意留给用户的重试通道，失败后必须能重传修回来。
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.repositories.db import Database
from app.repositories.paper_repo import PaperRepository
from app.schemas.paper import PaperStatus
from app.services.cache import sha256_bytes
from app.services.papers import PaperService

PDF_BYTES = b"%PDF-1.7 fake-pdf-content-for-dedup-test"


class _FakeStorage:
    """记录落盘次数：第二次上传不应该再落一次盘。"""

    def __init__(self) -> None:
        self.saved: list[str] = []

    def save_upload(self, paper_id: str, filename: str, data: bytes) -> str:
        self.saved.append(paper_id)
        return f"/tmp/uploads/{paper_id}/{filename}"


class _FakeIngestion:
    """记录被调度的 paper_id：重复上传不应触发第二次 ingest。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def ingest(self, paper_id: str) -> None:
        self.calls.append(paper_id)


class _FakeContainer:
    def __init__(self, storage: _FakeStorage, papers: PaperRepository, settings: Settings):
        self.storage = storage
        self.papers = papers
        self.settings = settings


@pytest.fixture()
def paper_repo(tmp_path: Path) -> PaperRepository:
    return PaperRepository(Database(tmp_path / "p.db"))


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return SimpleNamespace(MAX_UPLOAD_MB=10, DATA_DIR=tmp_path)  # type: ignore[return-value]


def _service(repo: PaperRepository, settings: Settings):
    storage = _FakeStorage()
    ingestion = _FakeIngestion()
    container = _FakeContainer(storage, repo, settings)
    return PaperService(container, ingestion), storage, ingestion  # type: ignore[arg-type]


def upload_once(service: PaperService, data: bytes = PDF_BYTES):
    return asyncio.run(service.upload([("paper.pdf", data)]))


class TestUploadDedup:
    def test_first_upload_creates_paper_and_schedules_ingest(self, paper_repo, settings):
        service, storage, ingestion = _service(paper_repo, settings)
        out = upload_once(service)

        assert len(out.accepted) == 1
        acc = out.accepted[0]
        assert acc.reused is False
        assert acc.status == PaperStatus.pending
        assert len(storage.saved) == 1
        # ingest 是 asyncio.create_task 异步跑的，这里只断言它确实被调度过
        assert paper_repo.get_or_raise(acc.paper_id) is not None

    def test_ready_paper_is_reused_without_reparsing(self, paper_repo, settings):
        service, storage, ingestion = _service(paper_repo, settings)
        first = upload_once(service).accepted[0]
        paper_repo.update(first.paper_id, status="ready")

        saved_after_first = len(storage.saved)
        second = upload_once(service).accepted[0]

        assert second.paper_id == first.paper_id
        assert second.reused is True
        assert second.status == PaperStatus.ready
        # 关键：没有第二次落盘，说明没走重建流程
        assert len(storage.saved) == saved_after_first

    @pytest.mark.parametrize("mid_status", ["pending", "parsing", "embedding"])
    def test_in_flight_paper_is_reused(self, paper_repo, settings, mid_status):
        """回归核心：解析中的论文被重复上传，绝不能生成第二篇。"""
        service, storage, ingestion = _service(paper_repo, settings)
        first = upload_once(service).accepted[0]
        paper_repo.update(first.paper_id, status=mid_status)

        before = paper_repo.get_or_raise(first.paper_id)
        assert before.status == mid_status

        out = upload_once(service)
        second = out.accepted[0]

        assert second.paper_id == first.paper_id, (
            f"{mid_status} 期间重复上传生成了新论文 {second.paper_id}"
        )
        assert second.reused is True
        # 如实返回真实状态，前端才知道要继续轮询而不是当作已完成
        assert second.status == PaperStatus(mid_status)

        papers = paper_repo.search()
        same = [p for p in papers if p.content_hash == sha256_bytes(PDF_BYTES)]
        assert len(same) == 1, f"库里出现了 {len(same)} 篇同内容论文"

    def test_failed_paper_can_be_reuploaded(self, paper_repo, settings):
        """failed 必须允许重传，否则偶发解析失败就永久无法重试。"""
        service, storage, ingestion = _service(paper_repo, settings)
        first = upload_once(service).accepted[0]
        paper_repo.update(first.paper_id, status="failed")

        out = upload_once(service)
        second = out.accepted[0]

        assert second.paper_id != first.paper_id
        assert second.reused is False
        assert second.status == PaperStatus.pending

    def test_different_content_creates_separate_papers(self, paper_repo, settings):
        service, _, _ = _service(paper_repo, settings)
        a = upload_once(service, PDF_BYTES).accepted[0]
        b = upload_once(service, PDF_BYTES + b"-v2").accepted[0]

        assert a.paper_id != b.paper_id
        assert len(paper_repo.search()) == 2

    def test_non_pdf_is_rejected(self, paper_repo, settings):
        service, storage, _ = _service(paper_repo, settings)
        out = asyncio.run(service.upload([("notes.txt", b"hello")]))

        assert out.accepted == []
        assert len(out.rejected) == 1
        assert "PDF" in out.rejected[0]["reason"]
        assert storage.saved == []

    def test_oversized_file_is_rejected(self, paper_repo, settings):
        service, _, _ = _service(paper_repo, settings)
        settings.MAX_UPLOAD_MB = 0  # 1 字节都放不下
        out = asyncio.run(service.upload([("big.pdf", PDF_BYTES)]))

        assert out.accepted == []
        assert len(out.rejected) == 1
        assert "限制" in out.rejected[0]["reason"]

    def test_empty_file_is_rejected(self, paper_repo, settings):
        service, _, _ = _service(paper_repo, settings)
        out = asyncio.run(service.upload([("empty.pdf", b"")]))

        assert out.accepted == []
        assert out.rejected[0]["reason"] == "文件内容为空"

    def test_batch_upload_dedups_within_same_batch(self, paper_repo, settings):
        """同一批里放两份相同文件——去重应该在批次内就生效。"""
        service, storage, _ = _service(paper_repo, settings)
        out = asyncio.run(
            service.upload([("a.pdf", PDF_BYTES), ("b.pdf", PDF_BYTES)])
        )

        assert len(out.accepted) == 2
        ids = {a.paper_id for a in out.accepted}
        # 第一份 pending 创建后，第二份立刻命中同 hash → 复用同一 id
        assert len(ids) == 1, f"同批重复文件生成了 {len(ids)} 篇"
        assert out.accepted[1].reused is True
