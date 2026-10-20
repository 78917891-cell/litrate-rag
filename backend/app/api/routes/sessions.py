"""会话管理：创建 / 列表 / 详情（含消息）/ 删除。"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ChatHistoryServiceDep
from app.schemas.chat import (
    MessageOut,
    SessionCreateRequest,
    SessionDetailOut,
    SessionOut,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", response_model=SessionOut)
def create_session(req: SessionCreateRequest, service: ChatHistoryServiceDep) -> SessionOut:
    return SessionOut(**service.create_session(paper_ids=req.paper_ids, title=req.title))


@router.get("", response_model=list[SessionOut])
def list_sessions(service: ChatHistoryServiceDep) -> list[SessionOut]:
    return [SessionOut(**s) for s in service.list_sessions()]


@router.get("/{session_id}", response_model=SessionDetailOut)
def get_session(session_id: str, service: ChatHistoryServiceDep) -> SessionDetailOut:
    detail = service.get_session(session_id)
    messages = detail.pop("messages", [])
    return SessionDetailOut(**detail, messages=[MessageOut(**m) for m in messages])


@router.delete("/{session_id}")
def delete_session(session_id: str, service: ChatHistoryServiceDep) -> dict:
    service.delete_session(session_id)
    return {"deleted": session_id}
