"""② 入库模块入口：分块 → BGE-M3 embedding → 写 Qdrant + BM25 稀疏索引。

真正实现：`app/services/ingestion.py`（流程）、`app/pipelines/chunking.py`（层级化分块）、
`app/adapters/embedding.py`（BGE-M3）、`app/repositories/vector_repo.py`（Qdrant）、
`app/repositories/bm25_repo.py`（BM25）。本入口只负责驱动它们。

用法（在 backend/ 目录执行）：
    python ingest.py ../data/samples/msva.pdf                 # 入库一篇
    python ingest.py ../data/samples/*.pdf                    # 批量入库（默认已 switched on 并发串行化）
    python ingest.py ../data/samples/msva.pdf --reingest      # 强制重解析（忽略解析缓存）

链路输出：
    排队 → 版面解析 → 图/表/公式分离 → 层级化分块（父子块 + 语义 overlap）
    → BGE-M3 向量化 → Qdrant 落盘 → BM25 索引同步 → 状态 ready
重复上传同一份 PDF 会被内容 sha256 识别并秒级复用。
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

from runtime import bootstrap, die, rebuild_bm25, warn_if_degraded


async def ingest_files(paths: list[Path], force: bool = False) -> int:
    settings, container = bootstrap()
    from app.services.ingestion import IngestionService
    from app.services.papers import PaperService

    warn_if_degraded(settings, container)

    # 强制重解析时清掉该论文的解析缓存，避免拿到旧结果
    if force:
        for p in paths:
            cache_key = p.stem
            cached = settings.DATA_DIR / "cache" / f"{cache_key}.json"
            if cached.exists():
                cached.unlink()
                print(f"· 已清除解析缓存：{cached.name}")

    repo = container.papers
    ingestion = IngestionService(container)
    paper_service = PaperService(container, ingestion)

    files: list[tuple[str, bytes]] = []
    for p in paths:
        if not p.exists():
            die(f"文件不存在：{p}")
        if p.suffix.lower() != ".pdf":
            die(f"只支持 PDF：{p.name}")
        files.append((p.name, p.read_bytes()))

    result = await paper_service.upload(files)
    accepted = result.accepted
    rejected = result.rejected
    for item in rejected:
        print(f"✗ {item.filename}：{item.reason}")

    pending = [a for a in accepted if a.status == "pending"]
    print(f"接受 {len(accepted)} 篇（待入库 {len(pending)}，复用 {len(accepted) - len(pending)}）")

    # 后台任务已由 upload 调度；这里等待它们跑完，让 CLI 有确定的退出时机
    for a in pending:
        await asyncio.wait_for(_wait_ready(repo, a.paper_id), timeout=600)
        paper = repo.get(a.paper_id)
        chunks = repo.count_chunks(a.paper_id) if hasattr(repo, "count_chunks") else None
        print(
            f"✓ {a.filename:<28} status={paper.status:<8}"
            f" 引擎={paper.parse_engine}"
            + (f" 分块={chunks}" if chunks is not None else "")
        )

    # BM25 是进程内内存索引，每次入库完要同步重建；向量库是持久化的，无需处理
    rebuild_bm25(container)
    total = len(repo.list_all())
    print(f"\n当前论文库：{total} 篇 ｜ 向量集合：{container.vector.name}")
    return 0


async def _wait_ready(repo, paper_id: str):
    """轮询等待入库完成（ IngestionService 在后台协程跑，CLI 需要确定的退出时机）。"""
    for _ in range(3000):
        paper = repo.get(paper_id)
        if paper is not None and paper.status in ("ready", "failed"):
            if paper.status == "failed":
                die(f"入库失败：{paper_id} {getattr(paper, 'message', '')}")
            return paper
        await asyncio.sleep(0.05)
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="论文入库：分块 + embedding + Qdrant + BM25")
    ap.add_argument("pdf", nargs="+", help="一个或多个 PDF 路径")
    ap.add_argument("--reingest", action="store_true", help="忽略解析缓存，强制重解析")
    args = ap.parse_args(argv)
    return asyncio.run(ingest_files([Path(p).expanduser().resolve() for p in args.pdf],
                                    force=args.reingest))


if __name__ == "__main__":
    raise SystemExit(main())
