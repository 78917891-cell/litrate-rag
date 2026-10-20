"""路由层依赖注入：只从容器取对象，不在路由里 new。"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.services.chat_history import ChatHistoryService
from app.services.comparison import ComparisonService
from app.services.container import Container
from app.services.feedback import FeedbackService
from app.services.generation import GenerationService
from app.services.ingestion import IngestionService
from app.services.papers import PaperService
from app.services.project import ProjectService


def container(request: Request) -> Container:
    return request.app.state.container  # type: ignore[no-any-return]


def paper_service(request: Request) -> PaperService:
    return request.app.state.paper_service  # type: ignore[no-any-return]


def generation_service(request: Request) -> GenerationService:
    return request.app.state.generation_service  # type: ignore[no-any-return]


def comparison_service(request: Request) -> ComparisonService:
    return request.app.state.comparison_service  # type: ignore[no-any-return]


def ingestion_service(request: Request) -> IngestionService:
    return request.app.state.ingestion_service  # type: ignore[no-any-return]


def chat_history_service(request: Request) -> ChatHistoryService:
    return request.app.state.chat_history_service  # type: ignore[no-any-return]


def feedback_service(request: Request) -> FeedbackService:
    return request.app.state.feedback_service  # type: ignore[no-any-return]


def project_service(request: Request) -> ProjectService:
    return request.app.state.project_service  # type: ignore[no-any-return]


ContainerDep = Annotated[Container, Depends(container)]
PaperServiceDep = Annotated[PaperService, Depends(paper_service)]
GenerationServiceDep = Annotated[GenerationService, Depends(generation_service)]
ComparisonServiceDep = Annotated[ComparisonService, Depends(comparison_service)]
IngestionServiceDep = Annotated[IngestionService, Depends(ingestion_service)]
ChatHistoryServiceDep = Annotated[ChatHistoryService, Depends(chat_history_service)]
FeedbackServiceDep = Annotated[FeedbackService, Depends(feedback_service)]
ProjectServiceDep = Annotated[ProjectService, Depends(project_service)]
