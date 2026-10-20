"""CrossEncoder 重排适配器。

RRF 融合后交给 CrossEncoder 精排，把「相关」提升到「真的能回答这个问题」。
优先级：本地 BGE-Reranker-v2 → DashScope 云端 → 直通（按 RRF 分数）。
"""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod

from app.core.errors import UpstreamError
from app.core.logging import get_logger
from app.core.retry import RetryPolicy, retry_sync

logger = get_logger(__name__)


class Reranker(ABC):
    name: str = "none"

    @abstractmethod
    def rerank_sync(self, query: str, docs: list[str], top_k: int) -> list[tuple[int, float]]:
        """返回 [(原始下标, 分数)]，按分数降序，取前 top_k。"""

    async def rerank(self, query: str, docs: list[str], top_k: int) -> list[tuple[int, float]]:
        if not docs:
            return []
        return await asyncio.to_thread(self.rerank_sync, query, docs, top_k)


class BgeReranker(Reranker):
    name = "bge_reranker"

    def __init__(self, model_name: str, device: str) -> None:
        self._model_name = model_name
        self._device = device
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from FlagEmbedding import FlagReranker

            self._model = FlagReranker(self._model_name, use_fp16=self._device.startswith("cuda"))
            self._kind = "flag"
        except Exception:  # noqa: BLE001
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self._model_name, device=self._device)
            self._kind = "st"
        return self._model

    def rerank_sync(self, query: str, docs: list[str], top_k: int) -> list[tuple[int, float]]:
        model = self._load()
        pairs = [[query, d] for d in docs]
        if getattr(self, "_kind", "flag") == "flag":
            scores = model.compute_score(pairs, normalize=True)
            if isinstance(scores, float):
                scores = [scores]
        else:
            scores = model.predict(pairs)
        ranked = sorted(enumerate(map(float, scores)), key=lambda x: x[1], reverse=True)
        return ranked[:top_k]


class DashScopeReranker(Reranker):
    name = "dashscope"

    def __init__(
        self,
        api_key: str,
        model: str = "gte-rerank",
        timeout: int = 60,
        retry: RetryPolicy | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._retry = retry or RetryPolicy()

    def _log_retry(self, attempt: int, exc: BaseException, delay: float) -> None:
        logger.info(
            "rerank_retry",
            extra={"extra_fields": {
                "model": self._model, "attempt": attempt,
                "delay_s": round(delay, 2), "reason": str(exc)[:120],
            }},
        )

    def rerank_sync(self, query: str, docs: list[str], top_k: int) -> list[tuple[int, float]]:
        import httpx

        url = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
        payload = {
            "model": self._model,
            "input": {"query": query, "documents": docs},
            "parameters": {"top_n": top_k, "return_documents": False},
        }

        def _call() -> dict:
            resp = httpx.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                timeout=self._timeout,
            )
            resp.raise_for_status()
            return resp.json()

        try:
            data = retry_sync(_call, self._retry, on_retry=self._log_retry)
        except httpx.HTTPStatusError as exc:
            raise UpstreamError(
                f"重排接口返回 {exc.response.status_code}",
                details={"status_code": exc.response.status_code, "body": exc.response.text[:200],
                         "model": self._model},
            ) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(f"重排接口不可达：{exc}", details={"model": self._model}) from exc

        results = data["output"]["results"]
        ranked = [(int(r["index"]), float(r["relevance_score"])) for r in results]
        ranked.sort(key=lambda x: x[1], reverse=True)
        return ranked[:top_k]


class PassthroughReranker(Reranker):
    """无重排：保留 RRF 给出的顺序（保证管线不断）。"""

    name = "passthrough"

    def rerank_sync(self, query: str, docs: list[str], top_k: int) -> list[tuple[int, float]]:
        n = len(docs)
        if n == 0:
            return []
        return [(i, float(n - i) / n) for i in range(min(top_k, n))]


def build_reranker(settings) -> Reranker:
    wanted = settings.RERANK_PROVIDER

    if wanted in ("auto", "bge_reranker"):
        try:
            rr = BgeReranker(settings.RERANK_MODEL, settings.RERANK_DEVICE)
            rr.rerank_sync("warmup", ["warmup doc"], 1)
            logger.info("reranker_selected", extra={"extra_fields": {"provider": rr.name}})
            return rr
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "reranker_unavailable",
                extra={"extra_fields": {"provider": "bge_reranker", "reason": str(exc)[:200]}},
            )
            if wanted == "bge_reranker":
                raise

    if wanted in ("auto", "dashscope") and settings.LLM_API_KEY:
        logger.info("reranker_selected", extra={"extra_fields": {"provider": "dashscope"}})
        return DashScopeReranker(
            settings.LLM_API_KEY,
            retry=RetryPolicy(max_attempts=max(1, settings.LLM_MAX_RETRIES)),
        )

    logger.warning("reranker_fallback", extra={"extra_fields": {"provider": "passthrough"}})
    return PassthroughReranker()


__all__ = ["Reranker", "BgeReranker", "DashScopeReranker", "PassthroughReranker", "build_reranker"]
