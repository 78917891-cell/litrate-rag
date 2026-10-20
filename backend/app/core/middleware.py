"""HTTP 中间件：请求 ID 贯穿 + 访问日志 + 响应头标记。"""
from __future__ import annotations

import time
import uuid
from typing import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import Timer, get_logger, request_id_var

RequestResponseEndpoint = Callable[[Request], Awaitable[Response]]


class RequestContextMiddleware(BaseHTTPMiddleware):
    """为每个请求生成 request_id，写入上下文、日志与响应头。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("X-Request-ID") or ""
        request_id = incoming if incoming.isascii() and incoming.isalnum() else uuid.uuid4().hex
        token = request_id_var.set(request_id)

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
            request_id_var.reset(token)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = str(timer.elapsed_ms)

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
