"""会话与消息仓储：对话历史持久化到 SQLite。

刷新页面、重启服务后对话不丢——这是研读场景的基本诉求
（一篇论文的精读对话往往跨多次会话）。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from app.core.errors import NotFoundError
from app.repositories.db import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ChatRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------ 会话
    def create_session(self, paper_ids: list[str] | None = None, title: str = "") -> dict:
        session_id = uuid.uuid4().hex[:12]
        now = _now()
        self.db.execute(
            "INSERT INTO sessions (session_id, title, paper_ids, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (session_id, title or "新对话", json.dumps(paper_ids or [], ensure_ascii=False), now, now),
        )
        return {
            "session_id": session_id,
            "title": title or "新对话",
            "paper_ids": paper_ids or [],
            "created_at": now,
            "updated_at": now,
            "message_count": 0,
        }

    def get_session(self, session_id: str) -> dict:
        row = self.db.query_one(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        )
        if row is None:
            raise NotFoundError(f"会话不存在：{session_id}")
        row["paper_ids"] = json.loads(row.get("paper_ids") or "[]")
        row["message_count"] = self._count_messages(session_id)
        return row

    def list_sessions(self, limit: int = 50) -> list[dict]:
        rows = self.db.query_all(
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.session_id)"
            " AS message_count FROM sessions s ORDER BY s.updated_at DESC LIMIT ?",
            (limit,),
        )
        for row in rows:
            row["paper_ids"] = json.loads(row.get("paper_ids") or "[]")
        return rows

    def touch_session(self, session_id: str, title: str = "") -> None:
        """更新 updated_at；首轮问答后用问题自动生成标题。"""
        if title:
            self.db.execute(
                "UPDATE sessions SET updated_at = ?, title = ? WHERE session_id = ?",
                (_now(), title[:80], session_id),
            )
        else:
            self.db.execute(
                "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
                (_now(), session_id),
            )

    def delete_session(self, session_id: str) -> None:
        self.get_session(session_id)  # 不存在则 404
        self.db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        self.db.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))

    # ------------------------------------------------------------------ 消息
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        citations: list | None = None,
        evidences: list | None = None,
    ) -> dict:
        message_id = uuid.uuid4().hex[:16]
        now = _now()
        self.db.execute(
            "INSERT INTO messages (message_id, session_id, role, content,"
            " citations_json, evidences_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                message_id,
                session_id,
                role,
                content,
                json.dumps(citations or [], ensure_ascii=False),
                json.dumps(evidences or [], ensure_ascii=False),
                now,
            ),
        )
        self.touch_session(session_id)
        return {
            "message_id": message_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "citations": citations or [],
            "evidences": evidences or [],
            "created_at": now,
        }

    def list_messages(self, session_id: str, limit: int = 200) -> list[dict]:
        rows = self.db.query_all(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC LIMIT ?",
            (session_id, limit),
        )
        for row in rows:
            row["citations"] = json.loads(row.pop("citations_json") or "[]")
            row["evidences"] = json.loads(row.pop("evidences_json") or "[]")
        return rows

    def _count_messages(self, session_id: str) -> int:
        row = self.db.query_one(
            "SELECT COUNT(*) AS n FROM messages WHERE session_id = ?", (session_id,)
        )
        return int(row["n"]) if row else 0
