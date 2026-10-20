"""论文元数据仓储：负责 SQL，不做业务判断。"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from app.domain.entities import (
    Chunk,
    Element,
    ElementType,
    Paper,
    Section,
)

_COLUMNS = (
    "paper_id,title,authors,year,venue,abstract,outline_json,file_path,content_hash,page_count,"
    "status,parse_engine,message,n_text,n_figure,n_table,n_formula,n_chunk,created_at,updated_at"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_section(d: dict) -> Section:
    return Section(
        id=d.get("id", ""),
        title=d.get("title", ""),
        level=int(d.get("level", 1)),
        page=int(d.get("page", 0)),
        children=[_to_section(c) for c in d.get("children", [])],
    )


def _row_to_paper(row: dict) -> Paper:
    raw_outline = row.get("outline_json") or "[]"
    try:
        outline = [_to_section(s) for s in json.loads(raw_outline)]
    except (json.JSONDecodeError, TypeError):
        outline = []
    return Paper(
        paper_id=row["paper_id"],
        title=row["title"],
        authors=row["authors"],
        year=row["year"],
        venue=row["venue"],
        abstract=row["abstract"],
        outline=outline,
        file_path=row["file_path"],
        content_hash=row.get("content_hash", ""),
        page_count=row["page_count"],
        status=row["status"],
        parse_engine=row["parse_engine"],
        message=row["message"],
        n_text=row["n_text"],
        n_figure=row["n_figure"],
        n_table=row["n_table"],
        n_formula=row["n_formula"],
        n_chunk=row["n_chunk"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_element(row: dict) -> Element:
    try:
        bbox = json.loads(row.get("bbox_json") or "[]")
    except (json.JSONDecodeError, TypeError):
        bbox = []
    return Element(
        element_id=row["element_id"],
        paper_id=row["paper_id"],
        element_type=ElementType(row["element_type"]),
        section_path=row["section_path"],
        page=row["page"],
        order=row["order_index"],
        text=row["text"],
        html=row["html"],
        latex=row["latex"],
        image_url=row["image_url"],
        caption=row["caption"],
        bbox=bbox,
    )


def _row_to_chunk(row: dict) -> Chunk:
    return Chunk(
        chunk_id=row["chunk_id"],
        paper_id=row["paper_id"],
        text=row["text"],
        element_id=row["element_id"],
        parent_chunk_id=row["parent_chunk_id"],
        role=row["role"],
        indexed=bool(row["indexed"]),
        page=row["page"],
        section_path=row["section_path"],
        element_type=ElementType(row["element_type"]),
        image_url=row["image_url"],
        figure_no=row["figure_no"],
        table_no=row["table_no"],
        token_estimate=row["token_estimate"],
    )


class PaperRepository:
    def __init__(self, db) -> None:
        self.db = db

    # ---------------------------------------------------------------- 论文
    def create(self, paper_id: str, title: str, file_path: str, content_hash: str = "") -> Paper:
        ts = _now()
        self.db.execute(
            "INSERT INTO papers(paper_id,title,file_path,content_hash,status,created_at,updated_at)"
            " VALUES(?,?,?,?,'pending',?,?)",
            (paper_id, title, file_path, content_hash, ts, ts),
        )
        return self.get(paper_id)  # type: ignore[return-value]

    def find_by_hash(self, content_hash: str) -> Paper | None:
        if not content_hash:
            return None
        row = self.db.query_one(
            f"SELECT {_COLUMNS} FROM papers WHERE content_hash=? ORDER BY created_at DESC LIMIT 1",
            (content_hash,),
        )
        return _row_to_paper(row) if row else None

    def get(self, paper_id: str) -> Paper | None:
        row = self.db.query_one(f"SELECT {_COLUMNS} FROM papers WHERE paper_id=?", (paper_id,))
        return _row_to_paper(row) if row else None

    def get_or_raise(self, paper_id: str) -> Paper:
        paper = self.get(paper_id)
        if paper is None:
            from app.core.errors import NotFoundError

            raise NotFoundError(f"论文不存在：{paper_id}")
        return paper

    def list_all(self) -> list[Paper]:
        rows = self.db.query_all(
            f"SELECT {_COLUMNS} FROM papers ORDER BY created_at DESC, paper_id DESC"
        )
        return [_row_to_paper(r) for r in rows]

    # ---------------------------------------------------------------- 元数据过滤
    @staticmethod
    def _like(raw: str) -> str:
        """LIKE 通配符转义：用户输入里的 %/_ 不当 wildcard 用。"""
        return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def search(
        self,
        q: str = "",
        year: str = "",
        venue: str = "",
        author: str = "",
    ) -> list[Paper]:
        """按学术元数据过滤论文：标题/摘要关键词 + 年份 + venue + 作者。

        全部参数可自由组合，空串表示不限制。用于「论文库筛选」与
        跨论文对比前的范围圈定。
        """
        sql = f"SELECT {_COLUMNS} FROM papers WHERE 1=1"
        params: list[object] = []
        if q.strip():
            like = f"%{self._like(q.strip())}%"
            sql += " AND (title LIKE ? ESCAPE '\\' OR abstract LIKE ? ESCAPE '\\')"
            params.extend([like, like])
        if year.strip():
            sql += " AND year=?"
            params.append(year.strip())
        if venue.strip():
            sql += " AND venue LIKE ? ESCAPE '\\'"
            params.append(f"%{self._like(venue.strip())}%")
        if author.strip():
            sql += " AND authors LIKE ? ESCAPE '\\'"
            params.append(f"%{self._like(author.strip())}%")
        sql += " ORDER BY created_at DESC, paper_id DESC"
        return [_row_to_paper(r) for r in self.db.query_all(sql, params)]

    def facets(self) -> dict[str, list[str]]:
        """论文库现有年份/venue 取值，供前端筛选下拉框使用。"""
        years = [
            r["year"]
            for r in self.db.query_all(
                "SELECT DISTINCT year FROM papers WHERE year IS NOT NULL AND year != ''"
                " ORDER BY year DESC"
            )
        ]
        venues = [
            r["venue"]
            for r in self.db.query_all(
                "SELECT DISTINCT venue FROM papers WHERE venue IS NOT NULL AND venue != ''"
                " ORDER BY venue"
            )
        ]
        return {"years": years, "venues": venues}

    def update(self, paper_id: str, **fields: object) -> None:
        if not fields:
            return
        fields = dict(fields)
        fields["updated_at"] = _now()
        cols = ", ".join(f"{c}=?" for c in fields)
        self.db.execute(
            f"UPDATE papers SET {cols} WHERE paper_id=?", (*fields.values(), paper_id)
        )

    def delete(self, paper_id: str) -> None:
        with self.db.transaction() as tx:
            tx.execute("DELETE FROM chunks WHERE paper_id=?", (paper_id,))
            tx.execute("DELETE FROM elements WHERE paper_id=?", (paper_id,))
            tx.execute("DELETE FROM papers WHERE paper_id=?", (paper_id,))

    # ---------------------------------------------------------------- 元素
    def replace_elements(self, paper_id: str, elements: list[Element]) -> None:
        with self.db.transaction() as tx:
            tx.execute("DELETE FROM elements WHERE paper_id=?", (paper_id,))
            tx.executemany(
                "INSERT INTO elements(element_id,paper_id,element_type,section_path,page,"
                "order_index,text,html,latex,image_url,caption,bbox_json)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        e.element_id,
                        e.paper_id,
                        e.element_type.value,
                        e.section_path,
                        e.page,
                        e.order,
                        e.text,
                        e.html,
                        e.latex,
                        e.image_url,
                        e.caption,
                        json.dumps(e.bbox, ensure_ascii=False),
                    )
                    for e in elements
                ],
            )

    def list_elements(
        self, paper_id: str, element_type: ElementType | None = None, limit: int = 500
    ) -> list[Element]:
        sql = (
            "SELECT element_id,paper_id,element_type,section_path,page,order_index,text,"
            "html,latex,image_url,caption,bbox_json FROM elements WHERE paper_id=?"
        )
        params: list[object] = [paper_id]
        if element_type is not None:
            sql += " AND element_type=?"
            params.append(element_type.value)
        sql += " ORDER BY page, order_index LIMIT ?"
        params.append(limit)
        return [_row_to_element(r) for r in self.db.query_all(sql, params)]

    # ---------------------------------------------------------------- 分块
    def replace_chunks(self, paper_id: str, chunks: list[Chunk]) -> None:
        with self.db.transaction() as tx:
            tx.execute("DELETE FROM chunks WHERE paper_id=?", (paper_id,))
            tx.executemany(
                "INSERT INTO chunks(chunk_id,paper_id,element_id,parent_chunk_id,role,indexed,"
                "text,page,section_path,element_type,image_url,figure_no,table_no,token_estimate)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        c.chunk_id,
                        c.paper_id,
                        c.element_id,
                        c.parent_chunk_id,
                        c.role,
                        1 if c.indexed else 0,
                        c.text,
                        c.page,
                        c.section_path,
                        c.element_type.value,
                        c.image_url,
                        c.figure_no,
                        c.table_no,
                        c.token_estimate,
                    )
                    for c in chunks
                ],
            )

    def list_chunks(self, paper_id: str, role: str = "child") -> list[Chunk]:
        rows = self.db.query_all(
            "SELECT * FROM chunks WHERE paper_id=? AND role=? ORDER BY page, chunk_id",
            (paper_id, role),
        )
        return [_row_to_chunk(r) for r in rows]

    def get_chunks(self, chunk_ids: list[str]) -> dict[str, Chunk]:
        if not chunk_ids:
            return {}
        marks = ",".join("?" * len(chunk_ids))
        rows = self.db.query_all(f"SELECT * FROM chunks WHERE chunk_id IN ({marks})", chunk_ids)
        return {r["chunk_id"]: _row_to_chunk(r) for r in rows}

    def iter_indexed_chunks(self, paper_id: str | None = None) -> list[Chunk]:
        sql = "SELECT * FROM chunks WHERE indexed=1"
        params: list[object] = []
        if paper_id:
            sql += " AND paper_id=?"
            params.append(paper_id)
        return [_row_to_chunk(r) for r in self.db.query_all(sql, params)]

    def delete_vector_payload(self, paper_id: str) -> None:
        """清空向量/稀疏索引时，仅删除分块记录（向量由向量仓储负责）。"""
        self.db.execute("DELETE FROM chunks WHERE paper_id=?", (paper_id,))
