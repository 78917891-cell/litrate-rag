"""Prompt 版本管理接口测试。

重点验证"版本号与代码常量严格一致"——这是答辩现场最容易翻车的不一致点：
文档写 v1.2、代码其实还是 v1.1，评委一问就露馅。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.pipelines import prompts as prompt_defs


def test_versions_endpoint_returns_current():
    client = TestClient(create_app())
    res = client.get("/api/v1/prompts/versions")
    assert res.status_code == 200
    body = res.json()
    assert body["current"] == prompt_defs.PROMPT_VERSION
    assert len(body["items"]) >= 1


def test_current_version_is_marked_current_and_unique():
    client = TestClient(create_app())
    body = client.get("/api/v1/prompts/versions").json()
    currents = [i for i in body["items"] if i["status"] == "current"]
    assert len(currents) == 1, "有且仅有一个 current 版本"
    # 代码常量变了但档案没补时，接口要自动补占位而非静默不一致
    assert currents[0]["version"] == prompt_defs.PROMPT_VERSION


def test_current_endpoint_matches_constant():
    client = TestClient(create_app())
    body = client.get("/api/v1/prompts/current").json()
    assert body["version"] == prompt_defs.PROMPT_VERSION


def test_capabilities_prompt_version_in_sync():
    """能力接口里的版本号必须与常量同步（原本是硬编码字符串）。

    该接口依赖 app.state.container，需走 with 上下文触发 lifespan 装配。
    """
    with TestClient(create_app()) as client:
        caps = client.get("/api/v1/system/capabilities").json()
    assert caps["prompt_version"] == prompt_defs.PROMPT_VERSION


def test_prompt_reaches_v14_with_nature_writing_rules():
    assert prompt_defs.PROMPT_VERSION == "v1.4"
    text = prompt_defs.SYSTEM_ANSWER
    for phrase in ("主张校准", "证据链五环", "小数位", "术语一致", "边界声明"):
        assert phrase in text, f"v1.4 系统提示缺少 {phrase}"
    client = TestClient(create_app())
    body = client.get("/api/v1/prompts/versions").json()
    v14 = [i for i in body["items"] if i["version"] == "v1.4"]
    assert len(v14) == 1
    assert v14[0]["status"] == "current"
    assert len(v14[0]["changes"]) >= 5


def test_archived_versions_have_evolution_story():
    """每个归档版本都要能说清"上一版问题 → 本版改动"，否则演进日志没有价值。"""
    client = TestClient(create_app())
    body = client.get("/api/v1/prompts/versions").json()
    for item in body["items"]:
        if item["status"] == "current":
            assert item["summary"], "当前版本必须有摘要"
        else:
            assert item["problem"], f"{item['version']} 缺少问题复盘描述"
