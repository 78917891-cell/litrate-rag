"""Embedding 适配器。

优先级：本地 BGE-M3（GPU） → DashScope 云端 → 哈希占位（仅用于跑通管线）。
所有实现统一为异步接口，重型同步推理放进线程池，不阻塞事件循环。
"""
from __future__ import annotations

import asyncio
import hashlib
import math
from abc import ABC, abstractmethod

from app.core.errors import UpstreamError
from app.core.logging import get_logger
from app.core.retry import RetryPolicy, retry_sync

logger = get_logger(__name__)


class Embedder(ABC):
    name: str = "unknown"
    dim: int = 1024

    def identity(self) -> str:
        """向量空间身份：provider + 具体模型 + 维度。

        借鉴 DeepTutor 的 embedding identity 约束：同一份向量索引只能用产出它的
        embedding 配置查询。换模型后即使维度相同（如两个 1024 维模型 / hash↔bge），
        向量空间也已改变，继续查旧集合会静默返回错误结果。调用方据此校验集合身份。
        具体模型名能拿到就带上（BGE-M3），拿不到就用 provider 名（hash）。
        """
        model = getattr(self, "_model_name", None) or getattr(self, "_model", None) or ""
        return f"{self.name}:{model}:{self.dim}"

    @abstractmethod
    def embed_sync(self, texts: list[str]) -> list[list[float]]: ...

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self.embed_sync, texts)

    async def embed_one(self, text: str) -> list[float]:
        vecs = await self.embed([text])
        return vecs[0] if vecs else [0.0] * self.dim


class BgeM3Embedder(Embedder):
    """本地 BGE-M3：支持多语言与长文本，中文论文场景效果好。"""

    name = "bge_m3"

    def __init__(self, model_name: str, device: str, dim: int) -> None:
        self._model_name = model_name
        self._device = device
        self.dim = dim
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        # 优先 FlagEmbedding（原生 BGE-M3），其次 sentence-transformers
        try:
            from FlagEmbedding import BGEM3FlagModel

            self._model = BGEM3FlagModel(self._model_name, use_fp16=self._device.startswith("cuda"))
            self._kind = "flag"
        except Exception:  # noqa: BLE001
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name, device=self._device)
            self._kind = "st"
        return self._model

    def embed_sync(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        if getattr(self, "_kind", "flag") == "flag":
            out = model.encode(texts, max_length=1024)["dense_vecs"]
            return [list(map(float, v)) for v in out]
        vecs = model.encode(texts, normalize_embeddings=True, batch_size=16)
        return [list(map(float, v)) for v in vecs]


class DashScopeEmbedder(Embedder):
    """云端 Embedding（OpenAI 兼容协议）。"""

    name = "dashscope"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        dim: int,
        timeout: int = 60,
        retry: RetryPolicy | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self.dim = dim
        self._timeout = timeout
        self._retry = retry or RetryPolicy()

    def _log_retry(self, attempt: int, exc: BaseException, delay: float) -> None:
        logger.info(
            "embed_retry",
            extra={"extra_fields": {
                "model": self._model, "attempt": attempt,
                "delay_s": round(delay, 2), "reason": str(exc)[:120],
            }},
        )

    def embed_sync(self, texts: list[str]) -> list[list[float]]:
        import httpx

        url = f"{self._base_url}/embeddings"
        payload = {"model": self._model, "input": texts}
        if self._model.startswith("text-embedding-v"):
            payload["dimensions"] = self.dim

        def _call() -> dict:
            resp = httpx.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=self._timeout,
            )
            resp.raise_for_status()
            return resp.json()

        try:
            data = retry_sync(_call, self._retry, on_retry=self._log_retry)
        except httpx.HTTPStatusError as exc:
            raise UpstreamError(
                f"向量化接口返回 {exc.response.status_code}",
                details={"status_code": exc.response.status_code, "body": exc.response.text[:200],
                         "model": self._model},
            ) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(f"向量化接口不可达：{exc}", details={"model": self._model}) from exc

        items = sorted(data.get("data", []), key=lambda d: d.get("index", 0))
        return [list(map(float, d["embedding"])) for d in items]


class HashEmbedder(Embedder):
    """确定性哈希向量：无模型、无网络，仅用于本地跑通管线与冒烟测试。

    语义质量很弱，但能让「上传 → 入库 → 检索 → 生成」全链路在没有模型和 API Key 时也能演示。
    """

    name = "hash"

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def embed_sync(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            tokens = _tokens(text)
            for tok in tokens:
                h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
                vec[h % self.dim] += 1.0
                vec[(h >> 16) % self.dim] += 0.5
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


def _tokens(text: str) -> list[str]:
    import re

    return re.findall(r"[\u4e00-\u9fff]{1,2}|[a-zA-Z0-9]+", text.lower())


def build_embedder(settings) -> Embedder:
    """按配置 + 实际可用来选择，绝不因为缺依赖而启动失败。"""
    wanted = settings.EMBED_PROVIDER
    dim = settings.EMBED_DIM

    if wanted in ("auto", "bge_m3"):
        try:
            emb = BgeM3Embedder(settings.EMBED_MODEL, settings.EMBED_DEVICE, dim)
            emb.embed_sync(["warmup"])
            logger.info("embedder_selected", extra={"extra_fields": {"provider": emb.name}})
            return emb
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "embedder_unavailable",
                extra={"extra_fields": {"provider": "bge_m3", "reason": str(exc)[:200]}},
            )
            if wanted == "bge_m3":
                raise

    if wanted in ("auto", "dashscope") and settings.LLM_API_KEY:
        emb = DashScopeEmbedder(
            settings.LLM_BASE_URL,
            settings.LLM_API_KEY,
            "text-embedding-v3",
            dim,
            retry=RetryPolicy(max_attempts=max(1, settings.LLM_MAX_RETRIES)),
        )
        logger.info("embedder_selected", extra={"extra_fields": {"provider": emb.name}})
        return emb

    logger.warning("embedder_fallback", extra={"extra_fields": {"provider": "hash"}})
    return HashEmbedder(dim)


__all__ = ["Embedder", "BgeM3Embedder", "DashScopeEmbedder", "HashEmbedder", "build_embedder"]
