"""依赖容器：统一装配配置、仓储与所有外部适配器。

路由层只通过容器拿依赖，不自己 new 对象，方便测试时整体替换。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.adapters.embedding import Embedder, build_embedder
from app.adapters.llm import LLMAdapter, build_llm, build_vlm
from app.adapters.pdf_parser import PdfParser, build_pdf_parser
from app.adapters.reranker import Reranker, build_reranker
from app.adapters.storage import LocalStorage
from app.core.config import Settings
from app.core.observability import DEFAULT_ALERTS, ObservabilityService
from app.repositories.bm25_repo import BM25Index
from app.repositories.db import Database
from app.repositories.feedback_repo import FeedbackRepository
from app.repositories.paper_repo import PaperRepository
from app.pipelines.index_manifest import build_index_manifest
from app.repositories.vector_repo import VectorStore, build_vector_store
from app.services.devlog import DevLogService


@dataclass
class Container:
    settings: Settings
    db: Database
    papers: PaperRepository
    feedback: FeedbackRepository
    vector: VectorStore
    bm25: BM25Index
    embedder: Embedder
    reranker: Reranker
    llm: LLMAdapter
    vlm: LLMAdapter
    storage: LocalStorage
    devlog: DevLogService
    pdf_parser: PdfParser
    obs: ObservabilityService

    # ------------------------------------------------------------------
    def capabilities(self) -> dict[str, str]:
        return {
            "pdf_parser": self.pdf_parser.engine,
            "embedder": self.embedder.name,
            "reranker": self.reranker.name,
            "vector_store": self.vector.name,
            "llm": f"{self.llm.name}:{self.llm.model}",
            "vlm": f"{self.vlm.name}:{self.vlm.model}",
            "degraded": str(self.llm.is_stub or self.embedder.name == "hash"),
        }

    def close(self) -> None:
        # 先释放 Qdrant 文件锁，再关 SQLite；顺序避免退出时残留锁文件
        self.vector.close()
        self.db.close()


def build_container(settings: Settings) -> Container:
    db = Database(settings.db_path)
    storage = LocalStorage(settings.upload_dir, settings.asset_dir, settings.parse_dir)
    devlog = DevLogService(settings.devlog_dir)
    pdf_parser = build_pdf_parser(settings, storage.asset_dir_for)
    # 先建 embedder：它的身份要绑定向量集合，防止换模型后查错向量空间
    embedder = build_embedder(settings)

    # 观测只写事件文件，不参与任何检索/生成决策；阈值来自 Settings，便于压测时单独调。
    obs = ObservabilityService(
        path=settings.obs_path,
        enabled=settings.OBS_ENABLED,
        alerts={
            **DEFAULT_ALERTS,
            "slow_ms": float(settings.OBS_SLOW_MS),
            "token_utilization": float(settings.OBS_TOKEN_UTILIZATION),
        },
        degrade_alert=settings.OBS_DEGRADE_ALERT > 0,
    )

    return Container(
        settings=settings,
        db=db,
        papers=PaperRepository(db),
        feedback=FeedbackRepository(db),
        vector=build_vector_store(
            settings, embedder.identity(), build_index_manifest(settings, embedder.identity())
        ),
        bm25=BM25Index(),
        embedder=embedder,
        reranker=build_reranker(settings),
        llm=build_llm(settings),
        vlm=build_vlm(settings),
        storage=storage,
        devlog=devlog,
        pdf_parser=pdf_parser,
        obs=obs,
    )


def rebuild_bm25(container: Container) -> int:
    """服务启动时从 SQLite 重建 BM25 索引（稀疏索引不落盘，避免与分块数据不一致）。"""
    chunks = container.papers.iter_indexed_chunks()
    container.bm25.rebuild([(c.chunk_id, c.text, c.paper_id) for c in chunks])
    return len(chunks)


def asset_path(container: Container, paper_id: str, name: str) -> Path | None:
    """安全的静态资源路径解析（防目录穿越）。"""
    if "/" in name or "\\" in name or ".." in name:
        return None
    base = container.storage.asset_dir / paper_id
    target = (base / name).resolve()
    if base.resolve() not in target.parents:
        return None
    return target if target.exists() else None


__all__ = ["Container", "build_container", "rebuild_bm25", "asset_path"]
