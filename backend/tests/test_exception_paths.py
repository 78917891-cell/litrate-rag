"""异常路径集成测试：解析失败 / LLM 超时与鉴权失效 / 向量库不可用。

覆盖的是「真实故障时长什么样」，不是把每个 except 分支打一遍：
- 上传接口 + 入库管线 + 失败状态落库（加密 / 损坏 PDF）
- Chat API + 生成服务 + 观测事件（超时 / 429 / 401 → 证据摘录降级）
- Chat API + 检索服务 + 观测事件（向量库挂掉 → BM25-only 降级）

所有注入都在容器实例上做，monkeypatch 在测试后自动还原；不碰线上 data/。
"""
from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.pdf_parser import PyMuPdfParser
from app.core.errors import PaperParseError, UpstreamError
from app.domain.entities import Chunk
from app.main import create_app

QUESTION = "What does the adapter use to fuse features?"


def _seed_paper(client: TestClient) -> str:
    """造一篇可检索的论文：dense 路为空也没关系，BM25 必须能命中。"""
    pid = "exc-" + uuid.uuid4().hex[:8]  # 参数化用例共用会话库，不能撞主键
    c = client.app.state.container
    c.papers.create(pid, "Adapter Methods Survey", str(Path(tempfile.gettempdir()) / "x.pdf"),
                    "exception-hash-" + pid)
    c.papers.update(
        pid, status="ready", title="Adapter Methods Survey",
        abstract="We study adapters and cross-attention fusion.", page_count=1,
    )
    chunk = Chunk(
        chunk_id=f"{pid}-c1", paper_id=pid,
        text="The adapter uses cross-attention to fuse features and improves accuracy by 3.2 points.",
        page=1, section_path="3. Method",
    )
    c.papers.replace_chunks(pid, [chunk])
    c.bm25.rebuild([(chunk.chunk_id, chunk.text, pid)])
    return pid


def _events_for(client: TestClient, rid: str) -> list[dict]:
    return [
        e for e in client.app.state.container.obs.read(limit=500)
        if e["request_id"] == rid
    ]


def _ask(client: TestClient) -> tuple[dict, list[dict]]:
    res = client.post("/api/v1/chat/query", json={"question": QUESTION})
    assert res.status_code == 200, res.text
    return res.json(), _events_for(client, res.headers["X-Request-ID"])


# ---------------------------------------------------------------- PDF 异常
def _upload_with_parse_error(monkeypatch, filename: str, content: bytes, error: PaperParseError):
    """上传 → 手动驱动入库，返回 (client, paper_id, 详情响应)。

    不让真实后台任务抢跑：monkeypatch 掉 _schedule_ingest 后同步 ingest，
    失败状态何时落库是确定的，测试不会靠 sleep 赌时序。
    """
    client = TestClient(create_app())
    client.__enter__()
    scheduled: list[str] = []
    monkeypatch.setattr(
        client.app.state.paper_service, "_schedule_ingest", lambda pid: scheduled.append(pid)
    )

    def broken(*args, **kwargs):
        raise error

    monkeypatch.setattr(client.app.state.container.pdf_parser, "parse", broken)
    res = client.post(
        "/api/v1/papers", files=[("files", (filename, content, "application/pdf"))]
    )
    assert res.status_code == 202
    body = res.json()
    assert not body["rejected"]
    pid = body["accepted"][0]["paper_id"]
    assert scheduled == [pid]

    with pytest.raises(PaperParseError, match=error.message[:8]):
        asyncio.run(client.app.state.ingestion_service.ingest(pid))
    return client, pid, client.get(f"/api/v1/papers/{pid}").json()


class TestPdfFailurePaths:
    def test_corrupted_pdf_marks_paper_failed_and_keeps_message(self, monkeypatch):
        """损坏文件：入库管线必须把解析失败落成 failed + 可操作提示，不是静默成功。"""
        client, _pid, detail = _upload_with_parse_error(
            monkeypatch, "broken.pdf", b"this is definitely not a PDF",
            PaperParseError(
                "PDF 无法打开，文件可能已损坏或不是有效的 PDF",
                details={"file": "broken.pdf"},
            ),
        )
        try:
            assert detail["status"] == "failed"
            assert "损坏" in detail["message"]
        finally:
            client.__exit__(None, None, None)

    def test_encrypted_pdf_marks_paper_failed_and_keeps_message(self, monkeypatch):
        """加密 PDF：提示要告诉用户下一步怎么做（去掉密码），而不是抛堆栈。"""
        client, _pid, detail = _upload_with_parse_error(
            monkeypatch, "locked.pdf", b"%PDF-1.7 encrypted payload",
            PaperParseError(
                "PDF 已加密：请先用阅读器去除密码后再上传",
                details={"file": "locked.pdf"},
            ),
        )
        try:
            assert detail["status"] == "failed"
            assert "去除密码" in detail["message"]
        finally:
            client.__exit__(None, None, None)

    def test_real_parser_rejects_corrupted_pdf_when_pymupdf_available(self):
        """有 PyMuPDF 的环境顺带验证真实解析器；没装则跳过，不让 CI 因依赖缺失变红。"""
        pytest.importorskip("fitz")
        folder = Path(tempfile.mkdtemp(prefix="literag-broken-pdf-"))
        broken = folder / "broken.pdf"
        broken.write_bytes(b"this is definitely not a PDF")
        parser = PyMuPdfParser(lambda pid: folder / "assets" / pid)
        with pytest.raises(PaperParseError) as raised:
            parser.parse(broken, folder / "work", "broken")
        assert "PDF 无法打开" in str(raised.value)
        assert raised.value.details["file"] == "broken.pdf"


# ---------------------------------------------------------------- LLM 异常
class TestLLMFailurePaths:
    @pytest.mark.parametrize(
        "error,match",
        [
            (httpx.ReadTimeout("model timeout"), "ReadTimeout"),
            (UpstreamError("API key 耗尽", details={"status_code": 429}), "UpstreamError"),
            (UpstreamError("鉴权失败", details={"status_code": 401}), "UpstreamError"),
        ],
    )
    def test_upstream_failure_degrades_to_evidence_excerpt(self, monkeypatch, error, match):
        """超时 / 429 / 401 都不能变成 500，也不能假装是模型生成的答案。"""
        with TestClient(create_app()) as client:
            _seed_paper(client)
            c = client.app.state.container

            async def boom(*args, **kwargs):
                raise error

            monkeypatch.setattr(c.llm, "chat", boom)
            monkeypatch.setattr(c.llm, "is_stub", False)

            body, events = _ask(client)

        assert body["degraded"] is True
        assert "生成模型调用失败" in body["degraded_reason"]
        assert match in body["degraded_reason"]
        assert "检索证据原文摘录" in body["answer"]
        assert body["evidences"]  # 降级也必须给出可核对的证据

        reasons = [e["attrs"].get("reason") for e in events if e["event"] == "degrade"]
        assert "llm_generate_failed" in reasons
        generation = [e for e in events if e["event"] == "generation"][-1]
        assert generation["attrs"]["degraded"] is True


# ---------------------------------------------------------------- 向量库异常
class TestVectorStoreFailurePaths:
    def test_vector_store_down_falls_back_to_bm25(self, monkeypatch):
        """向量库不可用：dense 路失败被观测到，稀疏路仍能给出证据。"""
        with TestClient(create_app()) as client:
            _seed_paper(client)
            c = client.app.state.container

            def down(*args, **kwargs):
                raise RuntimeError("qdrant is down")

            monkeypatch.setattr(c.vector, "search", down)

            body, events = _ask(client)

        assert body["degraded"] is True  # 测试环境本就是 stub LLM
        assert body["evidences"]
        retrieval = [e for e in events if e["event"] == "retrieval"][-1]
        attrs = retrieval["attrs"]
        assert attrs["vector_ok"] is False
        assert attrs["dense_hits"] == 0
        assert attrs["sparse_hits"] >= 1
        degrades = [e["attrs"] for e in events if e["event"] == "degrade"]
        assert any(
            d.get("reason") == "vector_recall_failed" and d.get("fallback") == "bm25_only"
            for d in degrades
        )
