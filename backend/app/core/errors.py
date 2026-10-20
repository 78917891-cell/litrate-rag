"""类型化错误体系。

所有对外错误统一走这里，客户端只会看到规范化结构：
    {"error": {"code": "...", "message": "...", "details": {...}, "request_id": "..."}}
绝不返回堆栈或内部细节。
"""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    """业务错误基类。"""

    code: str = "internal_error"
    http_status: int = 500
    default_message: str = "服务内部错误"

    def __init__(self, message: str | None = None, *, details: dict[str, Any] | None = None):
        self.message = message or self.default_message
        self.details = details or {}
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


class BadRequestError(AppError):
    code = "bad_request"
    http_status = 400
    default_message = "请求参数有误"


class ValidationFailedError(AppError):
    code = "validation_failed"
    http_status = 422
    default_message = "请求参数校验未通过"


class NotFoundError(AppError):
    code = "not_found"
    http_status = 404
    default_message = "资源不存在"


class ConflictError(AppError):
    code = "conflict"
    http_status = 409
    default_message = "资源状态冲突"


class PayloadTooLargeError(AppError):
    code = "payload_too_large"
    http_status = 413
    default_message = "上传文件过大"


class PaperParseError(AppError):
    """PDF 解析失败（加密 / 损坏 / 扫描版 / 超时）。

    这类错误会直接展示给用户，message 必须是可操作的中文提示，不是堆栈。
    """

    code = "paper_parse_failed"
    http_status = 422
    default_message = "论文解析失败"


class UnauthorizedError(AppError):
    code = "unauthorized"
    http_status = 401
    default_message = "未通过身份验证"


class ForbiddenError(AppError):
    code = "forbidden"
    http_status = 403
    default_message = "没有访问权限"


class RateLimitedError(AppError):
    code = "rate_limited"
    http_status = 429
    default_message = "请求过于频繁"


class UpstreamError(AppError):
    """下游（模型 / 向量库）调用失败。"""

    code = "upstream_error"
    http_status = 502
    default_message = "下游服务调用失败"


class ProviderUnavailableError(AppError):
    """依赖的模型/服务未配置，管线已降级但功能不可用。"""

    code = "provider_unavailable"
    http_status = 503
    default_message = "所需模型服务未就绪"


__all__ = [
    "AppError",
    "BadRequestError",
    "ValidationFailedError",
    "NotFoundError",
    "ConflictError",
    "PayloadTooLargeError",
    "PaperParseError",
    "UnauthorizedError",
    "ForbiddenError",
    "RateLimitedError",
    "UpstreamError",
    "ProviderUnavailableError",
]
