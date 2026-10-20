"""研读项目服务：项目 CRUD + 批注管理 + 会话挂载。

设计上刻意让项目与会话保持"引用"而非"归属"关系：
session 仍可独立存在（兼容现有对话页），项目只是把相关会话聚合起来，
这样即使项目被删，历史对话也不会连带丢失。
"""
from __future__ import annotations

from app.core.logging import get_logger
from app.repositories.project_repo import ProjectRepository
from app.schemas.project import ProjectDetailOut
from app.services.container import Container

logger = get_logger(__name__)


class ProjectService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.repo = ProjectRepository(container.db)

    # ------------------------------------------------------------------ CRUD
    def create(
        self,
        name: str = "",
        description: str = "",
        paper_ids: list[str] | None = None,
        session_ids: list[str] | None = None,
    ) -> dict:
        return self.repo.create(
            name=name,
            description=description,
            paper_ids=paper_ids,
            session_ids=session_ids,
        )

    def list_all(self, limit: int = 50) -> list[dict]:
        return self.repo.list_all(limit=limit)

    def get(self, project_id: str) -> ProjectDetailOut:
        project = self.repo.get(project_id)
        return ProjectDetailOut(
            **project,
            annotations=self.repo.list_annotations(project_id),
            papers=self._papers_of(project["paper_ids"]),
        )

    def update(
        self,
        project_id: str,
        name: str | None = None,
        description: str | None = None,
        paper_ids: list[str] | None = None,
        session_ids: list[str] | None = None,
    ) -> dict:
        return self.repo.update(
            project_id,
            name=name,
            description=description,
            paper_ids=paper_ids,
            session_ids=session_ids,
        )

    def delete(self, project_id: str) -> None:
        self.repo.delete(project_id)

    # ------------------------------------------------------------------ 批注
    def add_annotation(
        self,
        project_id: str,
        content: str,
        paper_id: str = "",
        target_type: str = "paper",
        target_id: str = "",
    ) -> dict:
        return self.repo.add_annotation(
            project_id,
            content,
            paper_id=paper_id,
            target_type=target_type,
            target_id=target_id,
        )

    def list_annotations(self, project_id: str) -> list[dict]:
        return self.repo.list_annotations(project_id)

    def delete_annotation(self, annotation_id: str) -> None:
        self.repo.delete_annotation(annotation_id)

    # ------------------------------------------------------------------ 内部
    def _papers_of(self, paper_ids: list[str]) -> list[dict]:
        """反查论文的展示用摘要信息；个别 id 查不到就跳过，不影响整体返回。"""
        out: list[dict] = []
        for pid in paper_ids:
            try:
                paper = self.c.papers.get(pid)
            except Exception as exc:  # noqa: BLE001 - 展示信息缺失不应阻断详情接口
                logger.warning("project_paper_lookup_failed", extra={"extra_fields": {
                    "paper_id": pid, "err": str(exc)[:200],
                }})
                continue
            if paper is None:
                continue
            out.append(
                {
                    "paper_id": paper.paper_id,
                    "title": paper.title,
                    "year": paper.year,
                    "venue": paper.venue,
                    "status": paper.status,
                }
            )
        return out
