"""对话中继：非流式问答 + SSE 流式问答 + 会话持久化。

持久化放在路由层编排：生成服务保持纯净（可单测），
会话创建 / 历史加载 / 问答落库由这里统一处理。
"""
from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.deps import ChatHistoryServiceDep, FeedbackServiceDep, GenerationServiceDep
from app.pipelines.prompts import list_presets
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    FeedbackIn,
    FeedbackOut,
    FeedbackStatsOut,
)

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/presets")
async def presets() -> list[dict]:
    """研读预设模板：前端据此渲染一键任务面板，发送时回传 preset id。"""
    return list_presets()


# ------------------------------------------------------------------ 用户反馈闭环
@router.post("/feedback", response_model=FeedbackOut, status_code=201)
async def submit_feedback(req: FeedbackIn, service: FeedbackServiceDep) -> FeedbackOut:
    """记录一次问答的用户打分（👍/👎 + 备注）。

    低分样本会进入 bad case 清单，用于反哺 Prompt 调参与评测集扩充——
    系统因此具备在线反馈迭代能力，不是一次性静态 RAG。
    """
    return service.submit(req)


@router.get("/feedback/stats", response_model=FeedbackStatsOut)
def feedback_stats(service: FeedbackServiceDep) -> FeedbackStatsOut:
    return service.stats()


@router.get("/feedback/bad-cases")
def feedback_bad_cases(service: FeedbackServiceDep, limit: int = 50) -> list[dict]:
    return service.bad_cases(limit=limit)


def _resolve_session(history: ChatHistoryServiceDep, req: ChatRequest) -> str:
    """没有 session_id 就自动建档；前端刷新后可凭 session_id 恢复历史。"""
    if req.session_id:
        return req.session_id
    return history.create_session(req.paper_ids)["session_id"]


@router.post("/query", response_model=ChatResponse)
async def query(
    req: ChatRequest,
    service: GenerationServiceDep,
    history: ChatHistoryServiceDep,
) -> ChatResponse:
    session_id = _resolve_session(history, req)
    if not req.history:
        req.history = history.load_history(session_id)
    resp = await service.answer(req)
    history.persist_qa(
        session_id,
        req.question,
        resp.answer,
        citations=[c.model_dump() for c in resp.citations],
        evidences=[e.model_dump() for e in resp.evidences],
    )
    resp.session_id = session_id
    return resp


@router.post("/stream")
async def stream(
    req: ChatRequest,
    service: GenerationServiceDep,
    history: ChatHistoryServiceDep,
) -> StreamingResponse:
    session_id = _resolve_session(history, req)
    if not req.history:
        req.history = history.load_history(session_id)

    collected: list[str] = []

    async def event_gen():
        done_citations: list[dict] = []
        try:
            async for event in service.stream_answer(req):
                etype = event.pop("type")
                if etype == "delta":
                    collected.append(event.get("text", ""))
                elif etype == "meta":
                    event["session_id"] = session_id
                elif etype == "done":
                    done_citations = event.get("citations", [])
                yield f"event: {etype}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:  # noqa: BLE001 - 流式中断也要给出可读错误
            payload = json.dumps({"message": str(exc)[:300]}, ensure_ascii=False)
            yield f"event: error\ndata: {payload}\n\n"
        finally:
            # 流式结束（含异常中断）后落库：至少保住已生成的部分
            if collected:
                history.persist_qa(
                    session_id, req.question, "".join(collected), citations=done_citations
                )

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
