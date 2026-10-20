"""重试策略测试。"""
import asyncio

import httpx
import pytest

from app.core.retry import (
    RetryPolicy,
    is_retryable,
    retry_sync,
    with_retry,
)


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://test/api")
    resp = httpx.Response(code, request=req)
    return httpx.HTTPStatusError(f"HTTP {code}", request=req, response=resp)


class TestIsRetryable:
    @pytest.mark.parametrize("code", [408, 425, 429, 500, 502, 503, 504])
    def test_transient_status_retryable(self, code):
        assert is_retryable(_status_error(code))

    @pytest.mark.parametrize("code", [400, 401, 403, 404, 422])
    def test_client_errors_not_retryable(self, code):
        assert not is_retryable(_status_error(code))

    def test_network_and_timeout_retryable(self):
        assert is_retryable(httpx.ReadTimeout("t"))
        assert is_retryable(httpx.ConnectError("c"))
        assert is_retryable(httpx.RemoteProtocolError("r"))

    def test_unrelated_error_not_retryable(self):
        assert not is_retryable(ValueError("boom"))


class TestRetryPolicy:
    def test_exponential_growth(self):
        p = RetryPolicy(max_attempts=5, base_delay=1.0, max_delay=8.0)
        delays = [p.delay(i) for i in range(1, 5)]
        assert delays[0] < delays[1] < delays[2] < delays[3]
        assert all(d <= 8.0 for d in delays)

    def test_jitter_stays_in_band(self):
        p = RetryPolicy(base_delay=1.0)
        for i in range(1, 4):
            d = p.delay(i)
            assert 0.75 * 2 ** (i - 1) <= d <= 1.25 * 2 ** (i - 1)


class TestRetrySync:
    def test_succeeds_after_transient_failures(self):
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise _status_error(429)
            return "ok"

        result = retry_sync(flaky, RetryPolicy(max_attempts=4, base_delay=0.001))
        assert result == "ok"
        assert len(calls) == 3

    def test_raises_after_max_attempts(self):
        calls = []

        def always_429():
            calls.append(1)
            raise _status_error(429)

        with pytest.raises(httpx.HTTPStatusError):
            retry_sync(always_429, RetryPolicy(max_attempts=3, base_delay=0.001))
        assert len(calls) == 3

    def test_non_retryable_fails_fast(self):
        calls = []

        def bad_request():
            calls.append(1)
            raise _status_error(400)

        with pytest.raises(httpx.HTTPStatusError):
            retry_sync(bad_request, RetryPolicy(max_attempts=5, base_delay=0.001))
        assert len(calls) == 1  # 不浪费重试


class TestWithRetryAsync:
    def test_async_retry(self):
        calls = []

        async def flaky():
            calls.append(1)
            if len(calls) < 2:
                raise _status_error(503)
            return 42

        assert asyncio.run(with_retry(flaky, RetryPolicy(max_attempts=3, base_delay=0.001))) == 42
        assert len(calls) == 2

    def test_on_retry_callback_fires(self):
        seen = []

        async def always_429():
            raise _status_error(429)

        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(
                with_retry(
                    always_429,
                    RetryPolicy(max_attempts=3, base_delay=0.001),
                    on_retry=lambda a, e, d: seen.append(a),
                )
            )
        assert seen == [1, 2]
