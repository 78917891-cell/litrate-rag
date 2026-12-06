"""论文服务：上传、列表、详情、删除、重新入库。"""
from __future__ import annotations

import asyncio
import uuid

from app.core.errors import BadRequestError, PayloadTooLargeError
from app.core.logging import get_logger
from app.schemas.paper import (
    ElementOut,
    IngestAccepted,
    PaperDetailOut,
    PaperOut,
    PaperStatus,
    UploadAcceptedOut,
)
from app.services.cache import sha256_bytes
from app.services.container import Container
from app.services.ingestion import IngestionService

logger = get_logger(__name__)

MAX_BYTES_FALLBACK = 80 * 1024 * 1024
DIMENSIONS = ["核心创新点", "方法要点", "数据集", "主要指标", "贡献"]


class PaperService:
    def __init__(self, container: Container, ingestion: IngestionService) -> None:
        self.c = container
        self.ingestion = ingestion
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ 上传
    async def upload(self, files: list[tuple[str, bytes]]) -> UploadAcceptedOut:
        max_bytes = self.c.settings.MAX_UPLOAD_MB * 1024 * 1024
        accepted: list[IngestAccepted] = []
        rejected: list[dict[str, str]] = []

        for filename, data in files:
            if not filename.lower().endswith(".pdf"):
                rejected.append({"filename": filename, "reason": "只支持 PDF 文件"})
                continue
            if not data:
                rejected.append({"filename": filename, "reason": "文件内容为空"})
                continue
            if len(data) > max_bytes:
                rejected.append(
                    {"filename": filename, "reason": f"超过 {self.c.settings.MAX_UPLOAD_MB}MB 限制"}
                )
                continue

            # 同一份文件重复上传：复用已有论文，不重复解析、不重复占显存。
            #
            # 为什么中间态（pending/parsing/embedding）也要复用：
            # 原先只认 status=="ready"，于是论文还在解析时被再次上传，
            # 会新建第二条记录并**再跑一遍完整 ingest**——同一份 PDF 占两份存储、
            # 两份向量、两次显存。触发路径很日常：网络慢重复点击、拖拽误落到两个文件、
            # 前端超时重试。
            #
            # 唯一例外是 failed：那个必须允许重传，否则用户遇到偶发解析失败就再也无法重试，
            # 只能去清库。返回时用 real 的现有状态（而非写死 ready），调用方才知道该继续轮询。
            content_hash = sha256_bytes(data)
            existing = self.c.papers.find_by_hash(content_hash)
            if existing is not None and existing.status != PaperStatus.failed:
                accepted.append(
                    IngestAccepted(
                        paper_id=existing.paper_id,
                        filename=filename,
                        status=existing.status,
                        reused=True,
                    )
                )
                continue

            paper_id = uuid.uuid4().hex[:12]
            title = filename.rsplit(".", 1)[0].replace("_", " ").strip()[:200]
            saved = self.c.storage.save_upload(paper_id, filename, data)
            self.c.papers.create(paper_id, title or filename, str(saved), content_hash)
            accepted.append(IngestAccepted(paper_id=paper_id, filename=filename, status="pending"))
            self._schedule_ingest(paper_id)

        return UploadAcceptedOut(accepted=accepted, rejected=rejected)

    def _schedule_ingest(self, paper_id: str) -> None:
        task = asyncio.create_task(self._safe_ingest(paper_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _safe_ingest(self, paper_id: str) -> None:
        try:
            await self.ingestion.ingest(paper_id)
        except Exception:  # noqa: BLE001 - 状态已由 ingestion 落库
            pass

    # ------------------------------------------------------------------ 查询
    def list_papers(
        self,
        q: str = "",
        year: str = "",
        venue: str = "",
        author: str = "",
    ) -> list[PaperOut]:
        """论文列表；带元数据过滤参数时按 年份/venue/作者/关键词 收窄。"""
        papers = self.c.papers.search(q=q, year=year, venue=venue, author=author)
        return [_to_out(p) for p in papers]

    def facets(self) -> dict[str, list[str]]:
        """现有年份/venue 取值，供前端筛选器渲染选项。"""
        return self.c.papers.facets()

    def detail(self, paper_id: str) -> PaperDetailOut:
        paper = self.c.papers.get_or_raise(paper_id)
        return _to_detail(paper)

    def elements(self, paper_id: str, element_type: str | None = None) -> list[ElementOut]:
        self.c.papers.get_or_raise(paper_id)
        from app.domain.entities import ElementType

        etype = None
        if element_type:
            try:
                etype = ElementType(element_type)
            except ValueError as exc:
                raise BadRequestError(f"未知的 element_type：{element_type}") from exc
        return [
            ElementOut(
                element_id=e.element_id,
                paper_id=e.paper_id,
                element_type=e.element_type,
                section_path=e.section_path,
                page=e.page,
                order=e.order,
                text=e.text,
                html=e.html,
                latex=e.latex,
                image_url=e.image_url,
                caption=e.caption,
                bbox=[round(v, 2) for v in e.bbox],
            )
            for e in self.c.papers.list_elements(paper_id, etype)
        ]

    # ------------------------------------------------------------------ 变更
    async def delete(self, paper_id: str) -> None:
        self.c.papers.get_or_raise(paper_id)
        await self.ingestion.drop_paper(paper_id)

    async def reingest(self, paper_id: str) -> None:
        paper = self.c.papers.get_or_raise(paper_id)
        if paper.status in ("parsing", "embedding"):
            raise BadRequestError("该论文正在入库中，请稍后再试")
        self._schedule_ingest(paper_id)


def _to_out(paper) -> PaperOut:
    return PaperOut(
        paper_id=paper.paper_id,
        title=paper.title,
        authors=paper.authors,
        year=paper.year,
        venue=paper.venue,
        page_count=paper.page_count,
        status=paper.status,  # type: ignore[arg-type]
        parse_engine=paper.parse_engine,
        message=paper.message,
        n_text=paper.n_text,
        n_figure=paper.n_figure,
        n_table=paper.n_table,
        n_formula=paper.n_formula,
        n_chunk=paper.n_chunk,
        created_at=paper.created_at,
        updated_at=paper.updated_at,
    )


def _to_detail(paper) -> PaperDetailOut:
    from app.schemas.paper import SectionNode

    def conv(s):
        return SectionNode(id=s.id, title=s.title, level=s.level, page=s.page,
                           children=[conv(c) for c in s.children])

    base = _to_out(paper)
    return PaperDetailOut(
        **base.model_dump(),
        abstract=paper.abstract,
        outline=[conv(s) for s in paper.outline],
    )


__all__ = ["PaperService", "DIMENSIONS", "MAX_BYTES_FALLBACK"]
