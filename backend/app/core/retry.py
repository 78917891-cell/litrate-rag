"""带指数退避的重试工具。

模型 API 的 429 / 5xx / 超时 / 网络抖动是常态，不是异常。
演示现场如果因为这些直接报错，项目就显得不成熟 —— 所以统一在这里自愈。
"""
from __future__ import annotations

import asyncio
import random
import time
from typing import Awaitable, Callable, TypeVar

import httpx

T = TypeVar("T")

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})


class RetryPolicy:
    def __init__(self, max_attempts: int = 4, base_delay: float = 0.8, max_delay: float = 12.0):
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay

    def delay(self, attempt: int) -> float:
        # 先算指数退避并叠加抖动，再统一封顶，保证实际延迟绝不超过 max_delay
        raw = self.base_delay * (2 ** (attempt - 1))
        raw *= 0.75 + 0.5 * random.random()
        return min(raw, self.max_delay)


DEFAULT_POLICY = RetryPolicy()


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS
    # 本项目自己的上游错误：4xx 里只有 429 值得重试
    from app.core.errors import UpstreamError

    if isinstance(exc, UpstreamError):
        details = exc.details or {}
        status = details.get("status_code")
        return status in RETRYABLE_STATUS or status is None
    return False


async def with_retry(
    fn: Callable[[], Awaitable[T]],
    policy: RetryPolicy = DEFAULT_POLICY,
    *,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
    should_retry: Callable[[BaseException], bool] = is_retryable,
) -> T:
    last: BaseException | None = None
    for attempt in range(1, policy.max_attempts + 1):
        try:
            return await fn()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt >= policy.max_attempts or not should_retry(exc):
                raise
            delay = policy.delay(attempt)
            if on_retry is not None:
                on_retry(attempt, exc, delay)
            await asyncio.sleep(delay)
    assert last is not None
    raise last


def retry_sync(
    fn: Callable[[], T],
    policy: RetryPolicy = DEFAULT_POLICY,
    *,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
    should_retry: Callable[[BaseException], bool] = is_retryable,
) -> T:
    """同步版本：给 embedding / rerank 这类在后台线程里跑的调用用。"""
    last: BaseException | None = None
    for attempt in range(1, policy.max_attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt >= policy.max_attempts or not should_retry(exc):
                raise
            delay = policy.delay(attempt)
            if on_retry is not None:
                on_retry(attempt, exc, delay)
            time.sleep(delay)
    assert last is not None
    raise last


__all__ = ["RetryPolicy", "DEFAULT_POLICY", "is_retryable", "with_retry", "retry_sync"]
