"""文档读取接口的契约测试。

这个接口的意义是让前端不必硬编码评测数字——报告改了，页面自动跟着变。
所以测试要盯住三件事：
1. 白名单内的文档能读到真实内容，且内容非空；
2. 白名单外 / 路径穿越一律拒绝（这是唯一能读到仓库文件的通道，必须锁死）；
3. 列表接口的 exists 与文件系统一致，避免页面显示"有报告"其实是空的。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.routes.docs_report import DOC_FILES
from app.main import create_app


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as c:
        yield c


def test_list_docs_matches_whitelist(client):
    res = client.get("/api/v1/docs")
    assert res.status_code == 200

    items = res.json()
    assert len(items) == len(DOC_FILES)
    assert {i["doc_id"] for i in items} == set(DOC_FILES)

    for item in items:
        assert item["path"] in DOC_FILES.values()
        assert isinstance(item["exists"], bool)
        # 回归护栏：这里曾因 mtime 类型写成 float 让前端 Date 解析出 NaN
        assert isinstance(item["updated_at"], int)


def test_read_eval_report_returns_markdown(client):
    res = client.get("/api/v1/docs/eval-report")
    assert res.status_code == 200

    body = res.json()
    assert body["doc_id"] == "eval-report"
    assert body["path"] == "docs/EVAL_REPORT.md"
    assert len(body["content"]) > 1000
    assert body["lines"] == body["content"].count("\n") + 1

    # 报告的骨架必须还在，否则前端 KPI 解析会静默产出 0 张卡片
    assert "Recall@6" in body["content"]
    assert "## 1. 总体对比" in body["content"]


def test_read_unknown_doc_is_404(client):
    res = client.get("/api/v1/docs/not-registered")
    assert res.status_code == 404
    err = res.json()["error"]
    assert err["code"] == "not_found"
    # 报错要把可用 id 告诉调用方，方便排查拼写
    assert "allowed" in err["details"]


@pytest.mark.parametrize(
    "tricky",
    [
        "..%2F..%2Fetc%2Fpasswd",
        "..%2F.env",
        "README.md",
        ".env",
    ],
)
def test_path_like_ids_are_rejected(client, tricky):
    """路径穿越与"白名单外文件名"必须同样被拒。

    实现上是 `DOC_FILES.get(doc_id)` 直接查表——不在表里就没有路径，
    根本走不到文件系统。这比"拼路径再校验前缀"更难写错。
    """
    res = client.get(f"/api/v1/docs/{tricky}")
    assert res.status_code == 404
    assert "content" not in (res.json().get("error", {}).get("details") or {})


def test_doc_exists_endpoint(client):
    assert client.get("/api/v1/docs/eval-report/exists").json() == {
        "doc_id": "eval-report",
        "exists": True,
    }


def test_every_whitelisted_doc_is_reachable_or_declared_missing(client):
    """白名单里登记了但文件不存在的，必须在 list 里如实显示 exists=false。

    防止有人删了文档却忘了摘白名单，导致前端点进去才 404。
    """
    # backend/tests/test_docs_report.py → parents[2] 才是仓库根
    root = Path(__file__).resolve().parents[2]
    listed = {i["doc_id"]: i for i in client.get("/api/v1/docs").json()}

    for doc_id, rel in DOC_FILES.items():
        on_disk = (root / rel).is_file()
        assert listed[doc_id]["exists"] is on_disk, f"{doc_id} 的 exists 与磁盘不一致"
        if not on_disk:
            assert client.get(f"/api/v1/docs/{doc_id}").status_code == 404
