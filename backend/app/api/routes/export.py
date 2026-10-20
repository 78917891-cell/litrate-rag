"""导出路由：BibTeX 文献条目 + 无依赖 .docx 研读笔记。

BibTeX 是亮点功能：精读后一键导出可被 Zotero / BibTeX 管理的引用条目；
Word 用标准库直接拼 OOXML，不引入 python-docx。
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Response
from fastapi.responses import PlainTextResponse

from app.api.deps import ContainerDep
from app.core.errors import NotFoundError
from app.schemas.export import DocxExportRequest
from app.services.export_service import DocxMessage, build_bibtex, messages_to_docx

router = APIRouter(prefix="/export", tags=["export"])

_DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _fetch_papers(container, paper_ids: list[str]):
    papers = []
    for pid in paper_ids:
        p = container.papers.get(pid)
        if p is not None:
            papers.append(p)
    if not papers:
        raise NotFoundError("没有可导出的论文（请确认 paper_id 正确且已入库）")
    return papers


@router.get("/bibtex")
async def export_bibtex(
    paper_ids: list[str] = Query(..., description="一个或多个 paper_id"),
    container: ContainerDep = None,
) -> PlainTextResponse:
    papers = _fetch_papers(container, paper_ids)
    bib = build_bibtex(papers)
    return PlainTextResponse(
        bib,
        headers={"Content-Disposition": "attachment; filename=literag.bib"},
    )


@router.get("/bibtex/{paper_id}")
async def export_bibtex_one(paper_id: str, container: ContainerDep = None) -> PlainTextResponse:
    return await export_bibtex([paper_id], container)


@router.post("/docx")
async def export_docx(payload: DocxExportRequest, container: ContainerDep = None) -> Response:
    msgs = [DocxMessage(role=m.role, content=m.content) for m in payload.messages]
    data = messages_to_docx(payload.title, msgs)
    return Response(
        content=data,
        media_type=_DOCX_MEDIA,
        headers={"Content-Disposition": "attachment; filename=literag-notes.docx"},
    )
