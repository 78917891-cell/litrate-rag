"""研读项目仓储：把"一次科研任务"整体持久化。

研读项目 = 多篇论文 + 多次会话 + 报告 + 对比表 + 批注。
做这一层的动机很实际：一篇论文的精读往往跨越好几天、好几个会话，
只存 session 的话，用户下次打开还是得重新选论文、重新找之前的结论。
项目层把"我在研究什么"这个语义显式存下来。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from app.core.errors import NotFoundError
from app.repositories.db import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProjectRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------ 项目
    def create(
        self,
        name: str = "",
        description: str = "",
        paper_ids: list[str] | None = None,
        session_ids: list[str] | None = None,
    ) -> dict:
        project_id = uuid.uuid4().hex[:12]
        now = _now()
        self.db.execute(
            "INSERT INTO study_projects (project_id, name, description, paper_ids,"
            " session_ids, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                project_id,
                name or "未命名研读项目",
                description,
                json.dumps(paper_ids or [], ensure_ascii=False),
                json.dumps(session_ids or [], ensure_ascii=False),
                now,
                now,
            ),
        )
        return self.get(project_id)

    def get(self, project_id: str) -> dict:
        row = self.db.query_one(
            "SELECT * FROM study_projects WHERE project_id = ?", (project_id,)
        )
        if row is None:
            raise NotFoundError(f"研读项目不存在：{project_id}")
        row["paper_ids"] = json.loads(row.get("paper_ids") or "[]")
        row["session_ids"] = json.loads(row.get("session_ids") or "[]")
        return row

    def list_all(self, limit: int = 50) -> list[dict]:
        rows = self.db.query_all(
            "SELECT * FROM study_projects ORDER BY updated_at DESC LIMIT ?", (limit,)
        )
        for row in rows:
            row["paper_ids"] = json.loads(row.get("paper_ids") or "[]")
            row["session_ids"] = json.loads(row.get("session_ids") or "[]")
        return rows

    def update(
        self,
        project_id: str,
        name: str | None = None,
        description: str | None = None,
        paper_ids: list[str] | None = None,
        session_ids: list[str] | None = None,
    ) -> dict:
        self.get(project_id)  # 不存在则 404
        fields: list[str] = []
        params: list = []
        if name is not None:
            fields.append("name = ?")
            params.append(name[:120])
        if description is not None:
            fields.append("description = ?")
            params.append(description)
        if paper_ids is not None:
            fields.append("paper_ids = ?")
            params.append(json.dumps(paper_ids, ensure_ascii=False))
        if session_ids is not None:
            fields.append("session_ids = ?")
            params.append(json.dumps(session_ids, ensure_ascii=False))
        if not fields:
            return self.get(project_id)
        fields.append("updated_at = ?")
        params.append(_now())
        params.append(project_id)
        self.db.execute(
            f"UPDATE study_projects SET {', '.join(fields)} WHERE project_id = ?",
            tuple(params),
        )
        return self.get(project_id)

    def delete(self, project_id: str) -> None:
        self.get(project_id)  # 不存在则 404
        self.db.execute("DELETE FROM annotations WHERE project_id = ?", (project_id,))
        self.db.execute("DELETE FROM study_projects WHERE project_id = ?", (project_id,))

    # ------------------------------------------------------------------ 批注
    def add_annotation(
        self,
        project_id: str,
        content: str,
        paper_id: str = "",
        target_type: str = "paper",
        target_id: str = "",
    ) -> dict:
        self.get(project_id)  # 项目不存在则 404
        annotation_id = uuid.uuid4().hex[:16]
        now = _now()
        self.db.execute(
            "INSERT INTO annotations (annotation_id, project_id, paper_id, target_type,"
            " target_id, content, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (annotation_id, project_id, paper_id, target_type, target_id, content, now),
        )
        self.db.execute(
            "UPDATE study_projects SET updated_at = ? WHERE project_id = ?", (_now(), project_id)
        )
        return {
            "annotation_id": annotation_id,
            "project_id": project_id,
            "paper_id": paper_id,
            "target_type": target_type,
            "target_id": target_id,
            "content": content,
            "created_at": now,
        }

    def list_annotations(self, project_id: str, limit: int = 200) -> list[dict]:
        return self.db.query_all(
            "SELECT * FROM annotations WHERE project_id = ?"
            " ORDER BY created_at ASC, rowid ASC LIMIT ?",
            (project_id, limit),
        )

    def delete_annotation(self, annotation_id: str) -> None:
        row = self.db.query_one(
            "SELECT * FROM annotations WHERE annotation_id = ?", (annotation_id,)
        )
        if row is None:
            raise NotFoundError(f"批注不存在：{annotation_id}")
        self.db.execute("DELETE FROM annotations WHERE annotation_id = ?", (annotation_id,))
