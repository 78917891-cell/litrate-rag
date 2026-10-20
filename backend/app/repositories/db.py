"""SQLite 元数据仓储层：论文 / 版面元素 / 分块。

SQLite 调用是同步的，所有写入串行化在一个互斥锁内，避免 "database is locked"。
重量级任务（Ingestion）由服务层放进线程池执行，不阻塞事件循环。
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable, Sequence

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    paper_id     TEXT PRIMARY KEY,
    title        TEXT NOT NULL DEFAULT '',
    authors      TEXT NOT NULL DEFAULT '',
    year         TEXT NOT NULL DEFAULT '',
    venue        TEXT NOT NULL DEFAULT '',
    abstract     TEXT NOT NULL DEFAULT '',
    outline_json TEXT NOT NULL DEFAULT '[]',
    file_path    TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    page_count   INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'pending',
    parse_engine TEXT NOT NULL DEFAULT '',
    message      TEXT NOT NULL DEFAULT '',
    n_text       INTEGER NOT NULL DEFAULT 0,
    n_figure     INTEGER NOT NULL DEFAULT 0,
    n_table      INTEGER NOT NULL DEFAULT 0,
    n_formula    INTEGER NOT NULL DEFAULT 0,
    n_chunk      INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS elements (
    element_id   TEXT PRIMARY KEY,
    paper_id     TEXT NOT NULL,
    element_type TEXT NOT NULL,
    section_path TEXT NOT NULL DEFAULT '',
    page         INTEGER NOT NULL DEFAULT 0,
    order_index  INTEGER NOT NULL DEFAULT 0,
    text         TEXT NOT NULL DEFAULT '',
    html         TEXT NOT NULL DEFAULT '',
    latex        TEXT NOT NULL DEFAULT '',
    image_url    TEXT NOT NULL DEFAULT '',
    caption      TEXT NOT NULL DEFAULT '',
    bbox_json    TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id        TEXT PRIMARY KEY,
    paper_id        TEXT NOT NULL,
    element_id      TEXT NOT NULL DEFAULT '',
    parent_chunk_id TEXT NOT NULL DEFAULT '',
    role            TEXT NOT NULL DEFAULT 'child',
    indexed         INTEGER NOT NULL DEFAULT 1,
    text            TEXT NOT NULL DEFAULT '',
    page            INTEGER NOT NULL DEFAULT 0,
    section_path    TEXT NOT NULL DEFAULT '',
    element_type    TEXT NOT NULL DEFAULT 'text',
    image_url       TEXT NOT NULL DEFAULT '',
    figure_no       TEXT NOT NULL DEFAULT '',
    table_no        TEXT NOT NULL DEFAULT '',
    token_estimate  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_elements_paper ON elements(paper_id, element_type);
CREATE INDEX IF NOT EXISTS idx_elements_order ON elements(paper_id, order_index);
CREATE INDEX IF NOT EXISTS idx_chunks_paper ON chunks(paper_id, role);
CREATE INDEX IF NOT EXISTS idx_chunks_indexed ON chunks(indexed);

CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT PRIMARY KEY,
    title       TEXT NOT NULL DEFAULT '',
    paper_ids   TEXT NOT NULL DEFAULT '[]',
    created_at  TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS messages (
    message_id   TEXT PRIMARY KEY,
    session_id   TEXT NOT NULL,
    role         TEXT NOT NULL,
    content      TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    evidences_json TEXT NOT NULL DEFAULT '[]',
    created_at   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS feedback (
    feedback_id TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL DEFAULT '',
    message_id  TEXT NOT NULL DEFAULT '',
    question    TEXT NOT NULL DEFAULT '',
    answer      TEXT NOT NULL DEFAULT '',
    rating      TEXT NOT NULL DEFAULT 'up',
    comment     TEXT NOT NULL DEFAULT '',
    error_type  TEXT NOT NULL DEFAULT '',
    paper_ids   TEXT NOT NULL DEFAULT '[]',
    created_at  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at);
CREATE INDEX IF NOT EXISTS idx_feedback_rating ON feedback(rating);

-- 研读项目：一次科研任务 = 多篇论文 + 多次对话 + 报告 + 对比表 + 批注
CREATE TABLE IF NOT EXISTS study_projects (
    project_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL DEFAULT '',
    description  TEXT NOT NULL DEFAULT '',
    paper_ids    TEXT NOT NULL DEFAULT '[]',
    session_ids  TEXT NOT NULL DEFAULT '[]',
    created_at   TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_projects_updated ON study_projects(updated_at);

-- 项目批注：可挂在论文 / 分块 / 图 / 表上
CREATE TABLE IF NOT EXISTS annotations (
    annotation_id TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL,
    paper_id      TEXT NOT NULL DEFAULT '',
    target_type   TEXT NOT NULL DEFAULT 'paper',
    target_id     TEXT NOT NULL DEFAULT '',
    content       TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_annotations_project ON annotations(project_id, created_at);
"""


class Database:
    """SQLite 元数据仓储。

    两个关键约束：
    1. 连接按线程隔离 —— 多线程共用同一个 sqlite3 连接会在并发事务时报
       "bad parameter or other API misuse"，入库是重活，一定会并发。
    2. 写操作串行化 —— 避免并发写入时拿到 database is locked。
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._local = threading.local()
        self._all_conns: list[sqlite3.Connection] = []

        conn = self._new_conn()
        conn.executescript(SCHEMA)
        conn.commit()
        self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """轻量列迁移：新增字段用 ALTER 补，避免老库直接起不来。"""
        existing = {row[1] for row in conn.execute("PRAGMA table_info(papers)").fetchall()}
        if "content_hash" not in existing:
            conn.execute("ALTER TABLE papers ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
            conn.commit()
        fb_cols = {row[1] for row in conn.execute("PRAGMA table_info(feedback)").fetchall()}
        if "error_type" not in fb_cols:
            conn.execute("ALTER TABLE feedback ADD COLUMN error_type TEXT NOT NULL DEFAULT ''")
            conn.commit()

    def _new_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        self._all_conns.append(conn)
        return conn

    @property
    def _conn(self) -> sqlite3.Connection:
        """当前线程专属连接（惰性创建）。"""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_conn()
            self._local.conn = conn
        return conn

    # ------------------------------------------------------------------ 无锁内部方法
    def _execute_nolock(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        return self._conn.execute(sql, params)

    def _executemany_nolock(self, sql: str, seq: Iterable[Sequence[Any]]) -> None:
        self._conn.executemany(sql, seq)

    # ------------------------------------------------------------------ 对外方法
    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._execute_nolock(sql, params)
            self._conn.commit()
            return cur

    def executemany(self, sql: str, seq: Iterable[Sequence[Any]]) -> None:
        with self._lock:
            self._executemany_nolock(sql, seq)
            self._conn.commit()

    def query_all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        # 读操作不需要全局锁：WAL 模式下读写不互斥，且连接已按线程隔离
        cur = self._conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.query_all(sql, params)
        return rows[0] if rows else None

    def transaction(self) -> "_Tx":
        return _Tx(self)

    def close(self) -> None:
        with self._lock:
            for conn in self._all_conns:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._all_conns.clear()


class _Tx:
    """批量写入事务，失败整体回滚。

    注意：事务块内必须走 execute/executemany 的无锁版本，
    锁已在 __enter__ 里持有，threading.Lock 不可重入。
    """

    def __init__(self, db: Database) -> None:
        self.db = db

    def __enter__(self) -> "_Tx":
        self.db._lock.acquire()
        self.db._execute_nolock("BEGIN")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        conn = self.db._conn
        try:
            if exc_type is None:
                conn.commit()
            else:
                conn.rollback()
        finally:
            self.db._lock.release()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        self.db._execute_nolock(sql, params)

    def executemany(self, sql: str, seq: Iterable[Sequence[Any]]) -> None:
        self.db._executemany_nolock(sql, seq)
