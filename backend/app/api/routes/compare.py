"""多篇论文横向对比。"""
from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from app.api.deps import ComparisonServiceDep
from app.schemas.chat import CompareRequest, CompareResponse

router = APIRouter(prefix="/compare", tags=["compare"])


@router.post("", response_model=CompareResponse)
async def compare(req: CompareRequest, service: ComparisonServiceDep) -> CompareResponse:
    return await service.compare(req)


@router.get("/export")
async def compare_export(
    paper_ids: list[str] = Query(..., description="要对比的论文 id，可重复传多次"),
    service: ComparisonServiceDep = None,
) -> PlainTextResponse:
    """导出对比表为 CSV（研究生写综述可直接复用）。"""
    csv_text = await service.compare_csv(CompareRequest(paper_ids=paper_ids))
    return PlainTextResponse(
        csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=literag_compare.csv"},
    )
