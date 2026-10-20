"""研读项目持久化：项目 CRUD + 批注 + 级联删除。

用真实 SQLite（临时目录）跑仓储层，不 mock——保住"集成测试不 mock 服务层"的底线。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.errors import NotFoundError
from app.main import create_app
from app.repositories.db import Database
from app.repositories.project_repo import ProjectRepository


@pytest.fixture()
def repo(tmp_path: Path) -> ProjectRepository:
    return ProjectRepository(Database(tmp_path / "t.db"))


# ------------------------------------------------------------------ 仓储层
def test_create_project_defaults(repo: ProjectRepository):
    p = repo.create(name="语义分割综述")
    assert p["project_id"]
    assert p["name"] == "语义分割综述"
    assert p["paper_ids"] == []
    assert p["session_ids"] == []
    assert p["created_at"]


def test_create_project_with_papers_and_sessions(repo: ProjectRepository):
    p = repo.create(name="P", paper_ids=["a", "b"], session_ids=["s1"])
    assert p["paper_ids"] == ["a", "b"]
    assert p["session_ids"] == ["s1"]


def test_get_project_roundtrip(repo: ProjectRepository):
    created = repo.create(name="P", paper_ids=["x"])
    fetched = repo.get(created["project_id"])
    assert fetched["name"] == "P"
    assert fetched["paper_ids"] == ["x"]


def test_get_missing_project_raises_not_found(repo: ProjectRepository):
    with pytest.raises(NotFoundError):
        repo.get("nope")


def test_list_projects_sorted_by_updated_desc(repo: ProjectRepository):
    a = repo.create(name="A")
    b = repo.create(name="B")
    # 更新 B 让它排到前面
    repo.update(b["project_id"], description="touched")
    names = [p["name"] for p in repo.list_all()]
    assert names[0] == "B"
    assert set(names) == {"A", "B"}
    assert a["project_id"]


def test_update_project_partial_fields(repo: ProjectRepository):
    p = repo.create(name="Old", description="d", paper_ids=["a"])
    updated = repo.update(p["project_id"], name="New")
    # 只改名，其余字段保持
    assert updated["name"] == "New"
    assert updated["description"] == "d"
    assert updated["paper_ids"] == ["a"]


def test_update_project_papers(repo: ProjectRepository):
    p = repo.create(name="P", paper_ids=["a"])
    updated = repo.update(p["project_id"], paper_ids=["a", "b", "c"])
    assert updated["paper_ids"] == ["a", "b", "c"]


def test_update_project_bumps_updated_at(repo: ProjectRepository):
    p = repo.create(name="P")
    updated = repo.update(p["project_id"], name="Q")
    assert updated["updated_at"] >= p["updated_at"]


def test_update_missing_project_raises(repo: ProjectRepository):
    with pytest.raises(NotFoundError):
        repo.update("nope", name="X")


def test_annotations_add_and_list(repo: ProjectRepository):
    p = repo.create(name="P")
    repo.add_annotation(p["project_id"], "第一篇是 baseline", paper_id="a")
    repo.add_annotation(p["project_id"], "Fig3 是关键", paper_id="a",
                        target_type="figure", target_id="fig3")
    items = repo.list_annotations(p["project_id"])
    assert len(items) == 2
    assert items[0]["content"] == "第一篇是 baseline"
    assert items[0]["target_type"] == "paper"
    assert items[1]["target_type"] == "figure"
    assert items[1]["target_id"] == "fig3"


def test_annotation_requires_existing_project(repo: ProjectRepository):
    with pytest.raises(NotFoundError):
        repo.add_annotation("nope", "content")


def test_delete_annotation(repo: ProjectRepository):
    p = repo.create(name="P")
    a = repo.add_annotation(p["project_id"], "to delete")
    repo.delete_annotation(a["annotation_id"])
    assert repo.list_annotations(p["project_id"]) == []


def test_delete_missing_annotation_raises(repo: ProjectRepository):
    with pytest.raises(NotFoundError):
        repo.delete_annotation("nope")


def test_delete_project_cascades_annotations(repo: ProjectRepository):
    p = repo.create(name="P")
    repo.add_annotation(p["project_id"], "note1")
    repo.add_annotation(p["project_id"], "note2")
    repo.delete(p["project_id"])
    assert repo.list_annotations(p["project_id"]) == []
    with pytest.raises(NotFoundError):
        repo.get(p["project_id"])


# ------------------------------------------------------------------ 接口层
def test_project_api_crud_and_annotations():
    with TestClient(create_app()) as client:
        # 创建
        res = client.post("/api/v1/projects", json={"name": "对比实验", "paper_ids": ["p1"]})
        assert res.status_code == 201
        pid = res.json()["project_id"]

        # 详情
        detail = client.get(f"/api/v1/projects/{pid}").json()
        assert detail["name"] == "对比实验"
        assert detail["paper_ids"] == ["p1"]
        assert detail["annotations"] == []

        # 批注
        res = client.post(
            f"/api/v1/projects/{pid}/annotations",
            json={"content": "p1 的指标偏高，怀疑数据泄漏", "paper_id": "p1"},
        )
        assert res.status_code == 201
        notes = client.get(f"/api/v1/projects/{pid}/annotations").json()
        assert len(notes) == 1
        assert notes[0]["content"].startswith("p1 的指标偏高")

        # 更新
        updated = client.put(f"/api/v1/projects/{pid}", json={"name": "对比实验 v2"}).json()
        assert updated["name"] == "对比实验 v2"

        # 列表
        assert any(p["project_id"] == pid for p in client.get("/api/v1/projects").json())

        # 删除
        assert client.delete(f"/api/v1/projects/{pid}").status_code == 200
        assert client.get(f"/api/v1/projects/{pid}").status_code == 404


def test_project_api_rejects_bad_annotation_target():
    with TestClient(create_app()) as client:
        pid = client.post("/api/v1/projects", json={"name": "P"}).json()["project_id"]
        res = client.post(
            f"/api/v1/projects/{pid}/annotations",
            json={"content": "x", "target_type": "invalid"},
        )
        assert res.status_code == 422


def test_full_research_flow_end_to_end():
    """答辩主链路：建项目 → 挂论文 → 写批注 → 刷新仍在 → 对比导出 → 术语表 → 删除。

    这条测试用真实 SQLite + 真实服务装配，串起本次新增的四个模块，
    任何一环回归都会在这里暴露。
    """
    with TestClient(create_app()) as client:
        ready = [p for p in client.get("/api/v1/papers").json() if p["status"] == "ready"]
        if len(ready) < 2:
            pytest.skip("样本论文不足 2 篇，跳过端到端链路测试")
        ids = [p["paper_id"] for p in ready[:2]]

        # 1) 建项目
        pid = client.post(
            "/api/v1/projects", json={"name": "E2E", "description": "端到端"}
        ).json()["project_id"]

        # 2) 挂论文
        assert client.put(f"/api/v1/projects/{pid}", json={"paper_ids": ids}).status_code == 200

        # 3) 写批注
        assert client.post(
            f"/api/v1/projects/{pid}/annotations",
            json={"content": "两篇都在 ADE20K 上评测", "paper_id": ids[0]},
        ).status_code == 201

        # 4) 重新读取（模拟刷新页面）
        detail = client.get(f"/api/v1/projects/{pid}").json()
        assert len(detail["papers"]) == 2
        assert len(detail["annotations"]) == 1
        assert all(p["status"] == "ready" for p in detail["papers"])

        # 5) 对比表 CSV 导出
        res = client.get(
            "/api/v1/compare/export",
            params=[("paper_ids", ids[0]), ("paper_ids", ids[1])],
        )
        assert res.status_code == 200
        assert "text/csv" in res.headers["content-type"]
        assert "对比维度" in res.text

        # 6) 术语表
        glossary = client.get(f"/api/v1/glossary/paper/{ids[0]}").json()
        assert glossary["degraded"] is False
        assert isinstance(glossary["acronyms"], list)

        # 7) Prompt 版本与代码常量一致
        versions = client.get("/api/v1/prompts/versions").json()
        assert versions["current"] == __import__("app.pipelines.prompts", fromlist=["PROMPT_VERSION"]).PROMPT_VERSION

        # 8) 删除后 404
        assert client.delete(f"/api/v1/projects/{pid}").status_code == 200
        assert client.get(f"/api/v1/projects/{pid}").status_code == 404


def test_api_created_project_is_cleaned_up():
    """防止接口层测试在真实库里留下脏项目（CI 反复跑会累积）。"""
    with TestClient(create_app()) as client:
        before = {p["project_id"] for p in client.get("/api/v1/projects").json()}
        pid = client.post("/api/v1/projects", json={"name": "_tmp_cleanup_"}).json()["project_id"]
        assert client.delete(f"/api/v1/projects/{pid}").status_code == 200
        after = {p["project_id"] for p in client.get("/api/v1/projects").json()}
        assert before == after
