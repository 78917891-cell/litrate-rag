"""万级语料基准：入库速度 / 检索延迟 / 内存占用。

**口径先说清**：
- 真实语料来自 `fetch_large_corpus.py`（CC BY 4.0），报告会带上来源、许可与 sha256；
- `--synthetic N` 只用来在没有外网时压链路，**不得宣称是真实大语料评测**；
- 这里跑的是 hash embedding + 内存 Qdrant，测的是「本项目的索引/检索代码在万级规模的行为」，
  不是 BGE/Milvus 的生产性能，也不是质量指标（Recall 看 retrieval_gate.py）。

数据全部落在临时 DATA_DIR，绝不覆盖线上 data/ / qdrant / 数字收据。

用法：
    python backend/scripts/corpus_benchmark.py --corpus ../data/large_corpus/papers.jsonl --docs 12000
    python backend/scripts/corpus_benchmark.py --synthetic 10000 --out ../data/corpus_benchmark.json
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import hashlib
import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Iterator

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.core.config import get_settings  # noqa: E402
from app.core.observability import percentile  # noqa: E402
from app.domain.entities import Element, ElementType  # noqa: E402
from app.pipelines.chunking import build_chunks  # noqa: E402
from app.services.retrieval import RetrievalService  # noqa: E402

BENCH_SCHEMA = "literag.corpus_benchmark.v1"


# ------------------------------------------------------------------ 内存
class _PMC(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def rss_mb() -> float:
    """Windows 进程工作集；非 Windows 返回 0 并在报告里注明不可测。"""
    if sys.platform != "win32":
        return 0.0
    try:
        counters = _PMC()
        counters.cb = ctypes.sizeof(_PMC)
        kernel = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = (
            ctypes.c_void_p, ctypes.POINTER(_PMC), ctypes.c_ulong
        )
        psapi.GetProcessMemoryInfo.restype = ctypes.c_bool
        ok = psapi.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        return round(counters.WorkingSetSize / 1024 / 1024, 1) if ok else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


# ------------------------------------------------------------------ 语料
def synthetic_rows(n: int) -> Iterator[dict]:
    """确定性合成语料：只用于压链路，报告里会明确标 synthetic。"""
    topics = [
        "cross-attention fusion", "hierarchical chunking", "retrieval augmented generation",
        "reranker distillation", "vision language model", "table structure recognition",
        "dense sparse retrieval", "faithfulness verification", "adapter fine tuning",
    ]
    for i in range(n):
        topic = topics[i % len(topics)]
        yield {
            "doc_id": f"synthetic-{i:06d}",
            "title": f"Synthetic Study of {topic} #{i}",
            "text": (
                f"This synthetic paper studies {topic} in setting {i % 17}. "
                f"The proposed adapter improves the evaluation score by {i % 9}.{i % 7} points. "
                + ("We compare against a dense retrieval baseline and report ablation results. " * 4)
            ),
            "year": str(2020 + i % 6), "venue": "synthetic", "authors": "",
        }


def read_rows(path: Path, limit: int) -> Iterator[dict]:
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            yield row
            limit -= 1
            if limit <= 0:
                return


def corpus_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# ------------------------------------------------------------------ 基准
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Literag 万级语料基准（非质量指标）")
    p.add_argument("--corpus", default="", help="规范化 JSONL（fetch_large_corpus.py 产物）")
    p.add_argument("--synthetic", type=int, default=0, help="合成语料条数；仅在无外网时使用")
    p.add_argument("--docs", type=int, default=10000, help="实际入库文档数")
    p.add_argument("--queries", type=int, default=50, help="检索延迟采样查询数")
    p.add_argument("--out", default="", help="报告 JSON 路径")
    p.add_argument("--no-vectors", action="store_true", help="跳过向量写入，只测 BM25 入库")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.corpus and not args.synthetic:
        print("需要 --corpus <jsonl> 或 --synthetic <n>；合成语料不能当真实评测")
        return 2

    root = tempfile.mkdtemp(prefix="literag-corpus-bench-")
    os.environ.update({
        "APP_ENV": "test", "DATA_DIR": root, "QDRANT_MODE": "memory",
        "EMBED_PROVIDER": "hash", "RERANK_PROVIDER": "none", "LLM_PROVIDER": "stub",
        "OBS_ENABLED": "0",  # 万级事件会刷爆观测文件，基准不需要它
    })
    get_settings.cache_clear()
    settings = get_settings()
    settings.ensure_dirs()

    source: dict[str, Any]
    if args.synthetic:
        rows: Iterator[dict] = synthetic_rows(min(args.synthetic, args.docs))
        source = {
            "kind": "synthetic",
            "warning": "合成语料，仅用于压链路；不得称为真实大语料评测",
        }
    else:
        corpus = Path(args.corpus)
        if not corpus.exists():
            print(f"语料文件不存在：{corpus}")
            return 2
        rows = read_rows(corpus, args.docs)
        manifest_path = corpus.with_name(corpus.name + ".manifest.json")
        meta = {}
        if manifest_path.exists():
            meta = json.loads(manifest_path.read_text(encoding="utf-8"))
            meta.pop("field_mapping", None)
        source = {
            "kind": "real_public_dataset" if meta else "local_jsonl_unverified",
            "path": str(corpus), "sha256": corpus_sha(corpus), "manifest": meta or None,
        }

    from app.services.container import build_container

    container = build_container(settings)
    try:
        baseline = rss_mb()
        t0 = time.perf_counter()
        n_docs = 0
        all_chunks: list[Any] = []
        embedder = container.embedder
        seen_ids: set[str] = set()  # 公开数据集里 id 会重复；不能让基准死在主键冲突上

        for row in rows:
            raw_id = str(row.get("doc_id") or f"doc-{n_docs}")[:70]
            pid = raw_id
            if pid in seen_ids:
                pid = f"{raw_id}-{n_docs}"
            seen_ids.add(pid)
            title = str(row.get("title") or "")[:300]
            text = str(row.get("text") or "")
            if not text:
                continue
            container.papers.create(
                pid, title or pid, "", "bench-" + hashlib.sha1(pid.encode()).hexdigest()
            )
            container.papers.update(
                pid, status="ready", title=title, abstract=text[:600],
                year=str(row.get("year") or "")[:16], venue=str(row.get("venue") or "")[:80],
            )
            element = Element(
                element_id=f"{pid}-e1", paper_id=pid, element_type=ElementType.text,
                section_path="1. Introduction", text=text[:4000],
            )
            chunks = build_chunks([element], pid, title)
            container.papers.replace_chunks(pid, chunks)
            all_chunks.extend(chunks)
            if not args.no_vectors:
                vectors = asyncio.run(embedder.embed([c.text for c in chunks]))
                container.vector.upsert(
                    [(c.chunk_id, vec, {"paper_id": pid}) for c, vec in zip(chunks, vectors)],
                    dim=settings.EMBED_DIM,
                )
            n_docs += 1
            if n_docs % 1000 == 0:
                print(f"  已入库 {n_docs} 篇 / {len(all_chunks)} 块…", flush=True)

        import_time = time.perf_counter() - t0
        after_index = rss_mb()
        t0 = time.perf_counter()
        container.bm25.rebuild([
            (c.chunk_id, c.text, c.paper_id) for c in all_chunks if c.indexed
        ])
        rebuilt = container.bm25.count()  # rebuild() 返回 None，条目数必须另取
        bm25_time = time.perf_counter() - t0

        # 检索采样：从已入库标题里取词，不调 LLM（RetrievalService 的 HyDE 在 stub 下自动跳过）
        service = RetrievalService(container)
        random.seed(42)
        sample_titles = [c.title for c in container.papers.list_all()[: args.queries * 2]]
        queries = [t.split()[0] if t.split() else "method" for t in sample_titles[: args.queries]]
        latencies: list[float] = []
        nonempty = 0
        for q in queries:
            t0 = time.perf_counter()
            outcome = asyncio.run(service.retrieve(q, top_k=5, mode="quick"))
            latencies.append((time.perf_counter() - t0) * 1000)
            nonempty += bool(outcome.hits)
        after_retrieval = rss_mb()

        report = {
            "schema": BENCH_SCHEMA,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
            "source": source,
            "config": {
                "docs": n_docs, "queries": len(queries),
                "vectors_indexed": not args.no_vectors,
                "data_dir": root,
            },
            "indexing": {
                "documents": n_docs,
                "chunks": len(all_chunks),
                "bm25_documents": rebuilt,
                "seconds": round(import_time, 2),
                "docs_per_sec": round(n_docs / import_time, 1) if import_time else 0.0,
                "chunks_per_sec": round(len(all_chunks) / import_time, 1) if import_time else 0.0,
                "bm25_rebuild_seconds": round(bm25_time, 2),
            },
            "retrieval": {
                "queries": len(queries),
                "latency_ms": {
                    "p50": round(percentile(latencies, 0.5), 1),
                    "p95": round(percentile(latencies, 0.95), 1),
                    "max": round(max(latencies), 1) if latencies else 0.0,
                },
                "nonempty_hits": nonempty,
                "note": "只测延迟与可用性，不是 Recall/忠实度等质量指标",
            },
            "memory_mb": {
                "baseline": baseline, "after_index": after_index,
                "after_retrieval": after_retrieval,
                "index_delta": round(after_index - baseline, 1),
                "measured": baseline > 0,
                "note": "Windows 进程工作集；非 Windows 返回 0 表示未测",
            },
            "environment": {
                "python": sys.version.split()[0], "embedder": container.embedder.name,
                "vector_store": container.vector.name, "reranker": container.reranker.name,
                "dim": settings.EMBED_DIM,
            },
            "caveats": [
                "hash embedding + 内存 Qdrant，不代表 BGE/Milvus 生产性能",
                "单次运行，无多次取中位数；机器负载会影响数字",
                "真实语料需带 manifest 才能确认来源与许可",
            ],
        }
        out = Path(args.out) if args.out else Path(BACKEND.parent / "data" / "corpus_benchmark.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print("=== Literag 万级语料基准 ===")
        print(f"  语料类型：{source['kind']}")
        print(f"  入库 {report['indexing']['documents']} 篇 / {report['indexing']['chunks']} 块，"
              f"{report['indexing']['seconds']}s（{report['indexing']['docs_per_sec']} docs/s）")
        print(f"  BM25 重建 {report['indexing']['bm25_documents']} 文档，"
              f"{report['indexing']['bm25_rebuild_seconds']}s")
        lat = report["retrieval"]["latency_ms"]
        print(f"  检索 p50 {lat['p50']}ms / p95 {lat['p95']}ms / max {lat['max']}ms"
              f"（非空 {nonempty}/{len(queries)}）")
        print(f"  内存 {report['memory_mb']['baseline']} → {report['memory_mb']['after_index']} MB"
              + ("" if report["memory_mb"]["measured"] else "（当前平台未测）"))
        print(f"  报告：{out}")
        if source["kind"] == "synthetic":
            print("  注意：延迟/吞吐不是质量指标；合成语料不得称为真实大语料评测")
        else:
            print("  注意：延迟/吞吐不是质量指标；hash embedding + 内存 Qdrant 不代表生产性能")
        return 0
    finally:
        container.close()


if __name__ == "__main__":
    raise SystemExit(main())
