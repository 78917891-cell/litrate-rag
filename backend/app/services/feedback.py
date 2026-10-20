"""用户反馈服务：打分入库 + bad case 统计。

服务层不依赖 HTTP 对象，只承接业务规则与编排；
仓储层负责落库，路由层只解析请求与格式化响应。
"""
from __future__ import annotations

import uuid

from app.core.errors import BadRequestError
from app.schemas.chat import FeedbackIn, FeedbackOut, FeedbackStatsOut
from app.services.container import Container


class FeedbackService:
    def __init__(self, container: Container) -> None:
        self.c = container

    def submit(self, req: FeedbackIn) -> FeedbackOut:
        if not req.question.strip() and not req.answer.strip():
            raise BadRequestError("反馈缺少 question/answer 上下文，无法归档")
        record = self.c.feedback.add(
            feedback_id=uuid.uuid4().hex,
            session_id=req.session_id,
            message_id=req.message_id,
            question=req.question,
            answer=req.answer,
            rating=req.rating,
            comment=req.comment.strip(),
            error_type=req.error_type,
            paper_ids=req.paper_ids,
        )
        return FeedbackOut(
            feedback_id=record["feedback_id"],
            rating=record["rating"],
            created_at=record["created_at"],
        )

    def stats(self) -> FeedbackStatsOut:
        return FeedbackStatsOut(**self.c.feedback.stats())

    def bad_cases(self, limit: int = 50) -> list[dict]:
        """差评样本清单：调 Prompt、扩充评测集的直接输入。"""
        return self.c.feedback.list_recent(limit=limit, rating="down")


__all__ = ["FeedbackService"]
