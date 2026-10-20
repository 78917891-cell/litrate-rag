"""开发日志路由：比赛要求的 Prompt 全链路留痕。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import ContainerDep
from app.schemas.devlog import DevLogListOut

router = APIRouter(prefix="/devlogs", tags=["devlogs"])


@router.get("", response_model=DevLogListOut)
def list_devlogs(
    container: ContainerDep,
    kind: str | None = Query(default=None, description="ingest/rewrite/embed/rerank/vlm/generate/compare"),
    paper_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> DevLogListOut:
    items = container.devlog.list(kind=kind, paper_id=paper_id, limit=limit, offset=offset)
    return DevLogListOut(total=container.devlog.count(), items=items)


@router.get("/export")
def export_devlogs(container: ContainerDep, limit: int = Query(default=200, ge=1, le=1000)) -> dict:
    return {"markdown": container.devlog.export_markdown(limit)}


@router.get("/stats")
def devlog_stats(container: ContainerDep) -> dict:
    kinds: dict[str, int] = {}
    for item in container.devlog.list(limit=1000):
        kinds[item.kind] = kinds.get(item.kind, 0) + 1
    return {"total": container.devlog.count(), "by_kind": kinds}
