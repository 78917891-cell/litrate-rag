"""HTTP 中间件：请求 ID 贯穿 + 访问日志 + 响应头标记。"""
from __future__ import annotations

import time
import uuid
from typing import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import Timer, get_logger, request_id_var
from app.core.observability import (
    bind_events,
    bind_service,
    bind_tokens,
    current_events,
    reset_events,
    reset_service,
    reset_tokens,
)

RequestResponseEndpoint = Callable[[Request], Awaitable[Response]]


class RequestContextMiddleware(BaseHTTPMiddleware):
    """为每个请求生成 request_id，写入上下文、日志与响应头。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("X-Request-ID") or ""
        request_id = incoming if incoming.isascii() and incoming.isalnum() else uuid.uuid4().hex
        token = request_id_var.set(request_id)

        # 观测绑定放在 call_next 之前：BaseHTTPMiddleware 会把下游放进新 task，
        # 但 ContextVar 在 task 创建时复制，且这里绑定的是**可变 list / dict**，
        # 下游 append / 累加对同一个对象生效，finally 里能完整取回。
        obs_service = getattr(getattr(request.app.state, "container", None), "obs", None)
        events_token = tokens_token = service_token = None
        event_count = 0
        if obs_service is not None:
            _, events_token = bind_events()
            _, tokens_token = bind_tokens()
            service_token = bind_service(obs_service)

        timer = Timer()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        except Exception:
            get_logger(__name__).exception(
                "unhandled_exception",
                extra={"extra_fields": {"path": request.url.path, "elapsed_ms": timer.elapsed_ms}},
            )
            raise
        finally:
            if obs_service is not None:
                # 一个请求一条 request 事件：聚合报告里 p95 只认它，避免把阶段耗时混进来
                obs_service.emit(
                    "request", request_id=request_id, method=request.method,
                    path=request.url.path, status=status, elapsed_ms=timer.elapsed_ms,
                )
                obs_service.alert("slow_ms", float(timer.elapsed_ms), request_id=request_id,
                                  path=request.url.path)
                if status >= 500:
                    obs_service.alert("error_5xx", 1.0, request_id=request_id,
                                      path=request.url.path, status=status)
                event_count = len(current_events())
                reset_events(events_token)
                reset_tokens(tokens_token)
                reset_service(service_token)
            request_id_var.reset(token)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = str(timer.elapsed_ms)
        if obs_service is not None:
            response.headers["X-Observability-Event-Count"] = str(event_count)

        # 访问日志（跳过健康检查，避免刷屏）
        if not request.url.path.endswith("/health"):
            get_logger("access").info(
                "request",
                extra={
                    "extra_fields": {
                        "request_id": request_id,
                        "method": request.method,
                        "path": request.url.path,
                        "status": status,
                        "elapsed_ms": timer.elapsed_ms,
                    }
                },
            )
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """基础安全响应头（上线加固清单的一部分）。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy", "default-src 'self'; frame-ancestors 'self'"
        )
        return response
