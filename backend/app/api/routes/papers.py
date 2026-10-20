"""论文管理路由：上传、列表、详情、版面元素、PDF 文件与预览图。"""
from __future__ import annotations

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse, Response

from app.api.deps import ContainerDep, PaperServiceDep
from app.core.errors import BadRequestError, NotFoundError
from app.schemas.paper import PaperDetailOut, PaperOut, UploadAcceptedOut

router = APIRouter(prefix="/papers", tags=["papers"])


@router.post("", response_model=UploadAcceptedOut, status_code=202)
async def upload(
    service: PaperServiceDep,
    files: list[UploadFile] = File(..., description="支持一次导入多篇 PDF"),
) -> UploadAcceptedOut:
    if not files:
        raise BadRequestError("请至少上传一个 PDF 文件")
    payloads: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        payloads.append((f.filename or "unnamed.pdf", data))
    return await service.upload(payloads)


@router.get("/facets")
def paper_facets(service: PaperServiceDep) -> dict:
    """论文库现有年份/venue 取值，供前端筛选下拉框。"""
    return service.facets()


@router.get("", response_model=list[PaperOut])
def list_papers(
    service: PaperServiceDep,
    q: str | None = Query(default=None, description="标题/摘要关键词"),
    year: str | None = Query(default=None, description="发表年份，如 2024"),
    venue: str | None = Query(default=None, description="会议/期刊，如 CVPR"),
    author: str | None = Query(default=None, description="作者姓名片段"),
) -> list[PaperOut]:
    return service.list_papers(q=q or "", year=year or "", venue=venue or "", author=author or "")


@router.get("/{paper_id}", response_model=PaperDetailOut)
def get_paper(paper_id: str, service: PaperServiceDep) -> PaperDetailOut:
    return service.detail(paper_id)


@router.get("/{paper_id}/elements")
def list_elements(
    paper_id: str,
    service: PaperServiceDep,
    element_type: str | None = Query(default=None, description="text/figure/table/formula"),
) -> list[dict]:
    return [e.model_dump() for e in service.elements(paper_id, element_type)]


@router.post("/{paper_id}/reingest", status_code=202)
async def reingest(paper_id: str, service: PaperServiceDep) -> dict:
    await service.reingest(paper_id)
    return {"paper_id": paper_id, "status": "scheduled"}


@router.delete("/{paper_id}", status_code=204)
async def delete_paper(paper_id: str, service: PaperServiceDep) -> Response:
    await service.delete(paper_id)
    return Response(status_code=204)


@router.get("/{paper_id}/file")
def get_pdf(paper_id: str, container: ContainerDep) -> FileResponse:
    from app.repositories.paper_repo import PaperRepository  # 避免循环依赖

    paper = PaperRepository(container.db).get(paper_id)
    if paper is None or not paper.file_path:
        raise NotFoundError("论文文件不存在")
    from pathlib import Path

    path = Path(paper.file_path)
    if not path.exists():
        raise NotFoundError("论文文件已被清理")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{paper.title[:60] or paper_id}.pdf",
        content_disposition_type="inline",
    )


@router.get("/{paper_id}/pages/{page_no}")
def get_page_png(paper_id: str, page_no: int, container: ContainerDep, dpi: int = 110) -> Response:
    from app.repositories.paper_repo import PaperRepository

    paper = PaperRepository(container.db).get(paper_id)
    if paper is None or not paper.file_path:
        raise NotFoundError("论文文件不存在")
    from pathlib import Path

    if dpi < 60 or dpi > 300:
        raise BadRequestError("dpi 取值需在 60~300 之间")
    try:
        data = container.storage.render_page_png(Path(paper.file_path), page_no, dpi)
    except IndexError as exc:
        raise NotFoundError(str(exc)) from exc
    return Response(content=data, media_type="image/png")


@router.get("/{paper_id}/assets/{name}")
def get_asset(paper_id: str, name: str, container: ContainerDep) -> Response:
    from app.services.container import asset_path

    target = asset_path(container, paper_id, name)
    if target is None:
        raise NotFoundError("版面切图不存在")
    media = "image/jpeg" if target.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    return Response(content=target.read_bytes(), media_type=media)
