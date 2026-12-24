"""Literag 服务入口：装配基础设施 + 路由 + 全局错误处理。"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.deps import ContainerDep  # noqa: F401 - 保持依赖别名可用
from app.api.routes import (
    chat,
    compare,
    devlogs,
    docs_report,
    export,
    glossary,
    health,
    papers,
    projects,
    prompts,
    sessions,
    workflow,
)
from app.core.config import get_settings
from app.core.errors import AppError, ValidationFailedError
from app.core.logging import get_logger, get_request_id, init_logging
from app.core.middleware import RequestContextMiddleware, SecurityHeadersMiddleware
from app.services.chat_history import ChatHistoryService
from app.services.comparison import ComparisonService
from app.services.container import Container, build_container, rebuild_bm25
from app.services.feedback import FeedbackService
from app.services.generation import GenerationService
from app.services.ingestion import IngestionService
from app.services.papers import PaperService
from app.services.project import ProjectService

logger = get_logger("literag")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    init_logging(settings.LOG_LEVEL, json_output=(settings.APP_ENV != "dev"))

    # 模型加载很重，放进线程池，避免阻塞启动
    container = await asyncio.to_thread(build_container, settings)
    docs = await asyncio.to_thread(rebuild_bm25, container)

    ingestion = IngestionService(container)
    app.state.container = container
    app.state.ingestion_service = ingestion
    app.state.paper_service = PaperService(container, ingestion)
    app.state.generation_service = GenerationService(container)
    app.state.comparison_service = ComparisonService(container)
    app.state.chat_history_service = ChatHistoryService(container)
    app.state.feedback_service = FeedbackService(container)
    app.state.project_service = ProjectService(container)

    logger.info(
        "service_started",
        extra={"extra_fields": {
            "env": settings.APP_ENV,
            "capabilities": container.capabilities(),
            "bm25_docs": docs,
        }},
    )
    try:
        yield
    finally:
        container.close()
        logger.info("service_stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Literag · 学术文献多模态 RAG 研读助手",
        version="0.1.0",
        description="版面解析 + VLM 视觉理解 + 混合检索 + 引用溯源",
        docs_url="/docs" if not settings.is_prod else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    # 中间件顺序：请求上下文 → CORS → 安全头
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-Response-Time-Ms", "X-Observability-Event-Count"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    # 路由挂在主应用上（而不是 mount 子应用），保证全局错误处理器统一生效
    from fastapi import APIRouter

    api_router = APIRouter(prefix=settings.API_PREFIX)
    api_router.include_router(health.router)
    api_router.include_router(papers.router)
    api_router.include_router(chat.router)
    api_router.include_router(compare.router)
    api_router.include_router(devlogs.router)
    api_router.include_router(sessions.router)
    api_router.include_router(export.router)
    api_router.include_router(prompts.router)
    api_router.include_router(projects.router)
    api_router.include_router(glossary.router)
    api_router.include_router(docs_report.router)
    api_router.include_router(workflow.router)
    app.include_router(api_router)

    # 探针直接挂在根路径，方便容器与前端探活
    app.include_router(health.router)

    _register_exception_handlers(app)
    return app


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _error_response(exc.http_status, exc.code, exc.message, exc.details)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = {
            "errors": [
                {"loc": ".".join(str(x) for x in e["loc"]), "msg": e["msg"]}
                for e in exc.errors()[:10]
            ]
        }
        return _error_response(
            ValidationFailedError.http_status, ValidationFailedError.code,
            ValidationFailedError.default_message, details,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unexpected_error", extra={"extra_fields": {"path": request.url.path}})
        return _error_response(500, "internal_error", "服务内部错误")


def _error_response(status: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
                "request_id": get_request_id(),
            }
        },
    )


app = create_app()


@app.get("/", tags=["meta"])
def root() -> dict:
    return {
        "name": "literag",
        "version": "0.1.0",
        "docs": "/docs",
        "api": get_settings().API_PREFIX,
    }


__all__ = ["create_app", "app", "Container"]
