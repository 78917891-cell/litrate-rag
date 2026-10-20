"""结构化 JSON 日志，贯穿 request_id；对疑似密钥内容做脱敏。"""
from __future__ import annotations

import json
import logging
import re
import sys
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_REDACTED = "***"

# 字段名黑名单：这些 key 的值一律打码（大小写不敏感）
_SENSITIVE_FIELDS = frozenset({
    "api_key", "apikey", "api-key", "token", "access_token", "authorization",
    "password", "passwd", "secret", "credential", "credentials", "key",
})

# 值形态正则：即使字段名看不出敏感，值形态像密钥也打码
_SECRET_VALUE_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{12,}"),                        # DashScope / OpenAI 风格
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}"),        # Authorization 头
    re.compile(r"(?i)\b(?:api[_-]?key|token|secret)[\"'\s:=]+[A-Za-z0-9._\-]{12,}"),
)


def _mask_value(value: Any) -> Any:
    """按值形态打码密钥样字符串；dict/list 递归处理。"""
    if isinstance(value, str):
        masked = value
        for pattern in _SECRET_VALUE_PATTERNS:
            masked = pattern.sub(_REDACTED, masked)
        return masked
    if isinstance(value, dict):
        return {k: (_REDACTED if str(k).lower() in _SENSITIVE_FIELDS else _mask_value(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_value(v) for v in value]
    return value


def _mask_text(text: str) -> str:
    masked = text
    for pattern in _SECRET_VALUE_PATTERNS:
        masked = pattern.sub(_REDACTED, masked)
    return masked


def get_request_id() -> str:
    return request_id_var.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": _mask_text(record.getMessage()),
            "request_id": getattr(record, "request_id", get_request_id()),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(_mask_value(extra))
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class _JsonLogger(logging.Logger):
    def bind(self, **fields: Any) -> "_LoggerAdapter":
        return _LoggerAdapter(self, fields)


class _LoggerAdapter(logging.LoggerAdapter):
    def process(self, msg: str, kwargs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        kwargs.setdefault("extra", {}).update({"extra_fields": self.extra})
        return msg, kwargs


def setup_logging(level: str = "INFO", *, json_output: bool | None = None) -> None:
    logging.setLoggerClass(_JsonLogger)
    if json_output is None:
        json_output = sys.stdout.isatty() is False

    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    if json_output:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s")
        )
    root.addHandler(handler)
    root.setLevel(level.upper())

    # 噪音抑制
    for name in ("httpx", "httpcore", "urllib3", "watchfiles"):
        logging.getLogger(name).setLevel(logging.WARNING)


class Timer:
    """简单计时器，用于把耗时写进日志与开发日志。"""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    @property
    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._start) * 1000)


def get_logger(name: str) -> "_JsonLogger":
    return logging.getLogger(name)  # type: ignore[return-value]


def init_logging(level: str = "INFO", *, json_output: bool | None = None) -> None:
    """统一入口：dev 用人类可读格式，prod/非 tty 用 JSON。"""
    setup_logging(level, json_output=json_output)
