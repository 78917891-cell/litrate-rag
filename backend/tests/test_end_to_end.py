"""端到端测试：从 HTTP 入口跑完整 RAG 主链路。

这里刻意不直接调 IngestionService / RetrievalService / GenerationService，
而是走真实的 FastAPI app：

    上传真实 PDF → 后台解析 → 分块入库 → 论文详情
    → 提问 → 混合检索 → 重排/MaxSim → 证据与引用 → 会话落库
    → devlog 与 observability 留痕

这个测试存在的意义是抓「每个模块都绿、串起来却断了」的问题：
例如上传成功但没有触发 ingest、检索拿到别的论文的证据、
答案有内容但引用对不上、响应返回了却没有写会话。
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

QUESTION = (
    "What does the end to end adapter tune and which benchmark reports 17.5 points?"
)
UNIQUE_METHOD = (
    "The end to end adapter tunes a crimson compressor using cross attention fusion "
    "and reports 17.5 points on Benchmark-X."
)


def _wait_until_ready(client: TestClient, paper_id: str) -> dict:
    """等后台 ingest 跑完；失败要带出论文状态里的可读错误。"""
    deadline = time.monotonic() + 30
    detail: dict = {}
    while time.monotonic() < deadline:
        detail = client.get(f"/api/v1/papers/{paper_id}").json()
        status = detail.get("status")
        if status == "ready":
            return detail
        if status == "failed":
            pytest.fail(f"论文入库失败：{detail.get('message')}")
        time.sleep(0.05)
    pytest.fail(f"论文入库超时，最后状态：{detail}")


def test_upload_pdf_to_cited_answer_end_to_end():
    """真实主链路：上传 PDF 后能检回原文，并给出可核对的引用与证据。"""
    pdf_bytes = _make_pdf()

    with TestClient(create_app()) as client:
        # 1) 服务可用性：端到端测试开始前先确认依赖都活着
        assert client.get("/api/v1/health").json() == {"status": "ok"}
        ready = client.get("/api/v1/health/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"
        assert all(ready.json()["checks"].values())

        # 2) 上传真实 PDF：走 HTTP multipart，不走 service 直调
        upload = client.post(
            "/api/v1/papers",
            files=[("files", ("e2e-adapter-study.pdf", pdf_bytes, "application/pdf"))],
        )
        assert upload.status_code == 202, upload.text
        accepted = upload.json()["accepted"]
        assert upload.json()["rejected"] == []
        assert len(accepted) == 1
        paper_id = accepted[0]["paper_id"]

        # 3) 等后台解析、分块、向量与 BM25 全部完成
        detail = _wait_until_ready(client, paper_id)
        assert detail["title"]
        assert detail["page_count"] >= 1
        assert detail["n_chunk"] >= 1
        assert detail["parse_engine"]

        # 4) 版面元素与原始 PDF 都能从 API 取回
        elements = client.get(f"/api/v1/papers/{paper_id}/elements").json()
        assert elements
        assert any(UNIQUE_METHOD[:24] in (e.get("text") or "") for e in elements)
        pdf_res = client.get(f"/api/v1/papers/{paper_id}/file")
        assert pdf_response_ok(pdf_res)

        # 5) 提问：限定 paper_ids，避免其他测试样本干扰证据归属
        res = client.post(
            "/api/v1/chat/query",
            json={"question": QUESTION, "paper_ids": [paper_id]},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        request_id = res.headers["X-Request-ID"]
        assert body["question"] == QUESTION
        assert body["session_id"]
        assert body["answer"]
        assert body["evidences"], "端到端链路必须返回可核对的证据"
        assert body["citations"], "端到端链路必须返回引用"
        assert all(e["paper_id"] == paper_id for e in body["evidences"])

        # 测试环境是 stub LLM，degraded=True 是如实降级，不是请求失败
        if body["degraded"]:
            assert "stub" in body["degraded_reason"].lower() or "未配置" in body["degraded_reason"]
        assert body["trace"] is not None
        assert body["trace"]["candidates"]
        assert body["trace"]["config_fingerprint"]
        assert body["citation_check"]
        assert body["evidence_capsule"]

        # 6) 会话持久化：刷新后仍能拿到这一轮问答
        session = client.get(f"/api/v1/sessions/{body['session_id']}").json()
        assert session["message_count"] >= 2
        assert any(QUESTION == m["content"] for m in session["messages"])

        # 7) 全链路留痕：devlog 覆盖入库与引用校验，观测事件覆盖本次请求
        kinds = {
            item["kind"]
            for item in client.get(
                "/api/v1/devlogs", params={"paper_id": paper_id, "limit": 100}
            ).json()["items"]
        }
        assert "ingest" in kinds
        assert "embed" in kinds

        events = [
            e for e in client.app.state.container.obs.read(limit=500)
            if e.get("request_id") == request_id
        ]
        event_names = {e["event"] for e in events}
        assert "request" in event_names
        assert "retrieval" in event_names
        assert "generation" in event_names

        # 收尾：删掉本测试上传的论文，保持测试库干净
        assert client.delete(f"/api/v1/papers/{paper_id}").status_code == 204


def _make_pdf() -> bytes:
    """构造一页含明确方法句与实验数字的 PDF，避免测试依赖仓库里的样本论文。"""
    fitz = _load_fitz()
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    text = "\n\n".join(
        [
            "End to End Adapter Study",
            "Abstract. This paper studies a crimson compressor and a cross attention "
            "fusion adapter for multispectral document retrieval.",
            "1. Introduction",
            "Academic retrieval must keep the exact method sentence traceable to the "
            "source PDF, because answers without traceable evidence are not useful "
            "for literature review.",
            "2. Method",
            UNIQUE_METHOD,
            "The fusion gate emits a narrow evidence capsule so the answer can cite "
            "the paper title, page, and section.",
            "3. Experiments",
            "On Benchmark-X the crimson compressor improves the score from 61.0 to 78.5 "
            "after cross attention fusion.",
        ]
    )
    assert page.insert_textbox(
        fitz.Rect(54, 64, 558, 728), text, fontsize=12, lineheight=1.45
    ) >= 0
    raw = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return raw


def _load_fitz():
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover - 老版本依赖名
        try:
            import fitz  # type: ignore[no-redef]
        except ImportError as exc:  # pragma: no cover
            pytest.skip(f"缺少 PyMuPDF，无法生成端到端测试 PDF：{exc}")
    return fitz


def pdf_response_ok(res) -> bool:
    return (
        res.status_code == 200
        and "application/pdf" in res.headers.get("content-type", "")
        and res.content.startswith(b"%PDF")
    )
