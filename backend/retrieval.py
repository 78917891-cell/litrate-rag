"""③ 检索 + 重排模块入口：混合召回 → RRF 融合 → CrossEncoder 精排 → 置信门控。

真正实现：`app/services/retrieval.py`（流程）、`app/pipelines/query_plan.py`（查询改写/意图路由）、
`app/pipelines/lexicon.py`（中英双语扩展 + 公式符号词典）、
`app/repositories/vector_repo.py`（稠密）、`app/repositories/bm25_repo.py`（稀疏）、
`app/adapters/reranker.py`（BGE-Reranker）。

用法（在 backend/ 目录执行）：
    python retrieval.py "这篇论文的核心创新点是什么？"
    python retrieval.py "Figure 3 在论证什么？" --top-k 6 --verbose
    python retrieval.py "两篇方法有什么区别？" --paper-ids 48f9d231873d --json

打印内容包含：查询扩展词、双路召回各自的排名、RRF 融合分、精排分、
是否被置信门控判为噪声、阶段耗时、锚点联动命中情况。
未配置 LLM API Key 也能跑——这段链路不依赖大模型。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from runtime import BACKEND_DIR, bootstrap, rebuild_bm25, warn_if_degraded

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


async def retrieve(question: str, paper_ids: list[str] | None, top_k: int):
    settings, container = bootstrap()
    warn_if_degraded(settings, container)
    rebuild_bm25(container)

    from app.services.retrieval import RetrievalService

    return await RetrievalService(container).retrieve(
        question, paper_ids=paper_ids or None, top_k=top_k
    )


def print_result(out, verbose: bool) -> None:
    print(f"原始查询  : {out.query_used}")
    if out.expanded_query != out.query_used:
        print(f"扩展查询  : {out.expanded_query}")
    if out.expand_terms:
        print(f"命中词典  : {', '.join(out.expand_terms[:8])}")
    if getattr(out, "feedback_terms", None):
        print(f"反馈复用  : {', '.join(out.feedback_terms[:8])}")
    if getattr(out, "adaptive_recall", False):
        print(f"自适应补召回: {out.adaptive_reason}（净增 {out.adaptive_gain} 条）")
    print()

    print("阶段耗时：")
    for s in out.stages:
        tail = f"  ({s.detail})" if s.detail else ""
        print(f"  {s.name:<16}{s.elapsed_ms:>5} ms{tail}")
    print()

    hits = out.hits
    print(f"最终证据 {len(hits)} 条 ｜ 候选 {len(out.candidates)} 条"
          f" ｜ 门控阈值 {round(out.gate_threshold, 4)}"
          f" ｜ 噪声丢弃 {out.noise_filtered} 条")
    for i, h in enumerate(hits, 1):
        c = h.chunk
        loc = f"p{c.page}"
        if c.figure_no:
            loc += f" · Fig.{c.figure_no}"
        if c.table_no:
            loc += f" · Tab.{c.table_no}"
        anchor = f" 锚点{','.join(c.ref_anchors[:3])}" if c.ref_anchors else ""
        print(
            f"  [{i}] {c.element_type.value:<8}{loc:<16}"
            f"融合={h.fused_score:.4f} 精排={h.rerank_score:.4f}"
            f" 稠密#{h.dense_rank or '-'} 稀疏#{h.sparse_rank or '-'}"
            f"{anchor}"
        )
        print(f"       {c.text[:110]}")
        if verbose and c.image_url:
            print(f"       图：{c.image_url}")

    gated = [h for h in out.candidates if h not in hits]
    if out.noise_filtered and not verbose:
        print(f"\n  （另有 {out.noise_filtered} 条候选被门控判为噪声，加 --verbose 查看）")
    elif verbose and gated:
        print(f"\n被丢弃的候选 {len(gated)} 条：")
        for h in gated[:10]:
            print(f"   ✕ 精排={h.rerank_score:.4f}  {h.chunk.text[:80]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="混合检索 + RRF 融合 + 精排")
    ap.add_argument("question", help="检索问题")
    ap.add_argument("--paper-ids", nargs="*", default=[], help="限定论文范围")
    ap.add_argument("--top-k", type=int, default=6, help="最终证据条数")
    ap.add_argument("--verbose", action="store_true", help="打印被丢弃候选与图片路径")
    ap.add_argument("--json", dest="json_out", default="", help="导出 JSON 到该路径")
    args = ap.parse_args(argv)

    out = asyncio.run(retrieve(args.question, args.paper_ids or None, args.top_k))

    if args.json_out:
        payload = {
            "question": out.query_used,
            "expanded_query": out.expanded_query,
            "expand_terms": out.expand_terms,
            "gate_threshold": out.gate_threshold,
            "noise_filtered": out.noise_filtered,
            "stages": [{"name": s.name, "ms": s.elapsed_ms, "detail": s.detail} for s in out.stages],
            "hits": [
                {
                    "rank": i,
                    "paper_id": h.chunk.paper_id,
                    "page": h.chunk.page,
                    "element_type": h.chunk.element_type.value,
                    "figure_no": h.chunk.figure_no,
                    "table_no": h.chunk.table_no,
                    "ref_anchors": h.chunk.ref_anchors,
                    "fused_score": h.fused_score,
                    "rerank_score": h.rerank_score,
                    "text": h.chunk.text,
                    "image_url": h.chunk.image_url,
                }
                for i, h in enumerate(out.hits, 1)
            ],
        }
        Path(args.json_out).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"✓ 已导出 {len(out.hits)} 条证据 → {args.json_out}")
        return 0

    print_result(out, args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
