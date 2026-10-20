"""多篇论文横向对比。"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ComparisonServiceDep
from app.schemas.chat import CompareRequest, CompareResponse

router = APIRouter(prefix="/compare", tags=["compare"])


@router.post("", response_model=CompareResponse)
async def compare(req: CompareRequest, service: ComparisonServiceDep) -> CompareResponse:
    return await service.compare(req)
