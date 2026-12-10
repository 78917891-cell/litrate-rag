"""命令行入口：离线导入论文、查看能力、导出 Prompt 日志。

用法（在 backend 目录执行）：
    python -m app.cli info
    python -m app.cli ingest a.pdf b.pdf
    python -m app.cli reindex            # 重建所有 ready 论文的索引
    python -m app.cli reindex -p <paper_id>
    python -m app.cli ask "这篇论文的核心方法是什么"
    python -m app.cli export-log ../docs/PROMPT_LOG_generated.md
"""
from __future__ import annotations

import argparse
import asyncio
import uuid
from pathlib import Path

from app.core.config import load_env_file, reload_settings


def _container():
    settings = reload_settings()
    settings.ensure_dirs()
    from app.core.logging import setup_logging

    setup_logging(settings.LOG_LEVEL, json_output=False)
    from app.services.container import build_container, rebuild_bm25

    c = build_container(settings)
    rebuild_bm25(c)
    return c


def cmd_info(_args) -> int:
    c = _container()
    print("=== Literag 运行时能力 ===")
    for k, v in c.capabilities().items():
        print(f"  {k:14s} {v}")
    print(f"  {'bm25_docs':14s} {c.bm25.count()}")
    print(f"  {'vector_docs':14s} {c.vector.count()}")
    print(f"  {'papers':14s} {len(c.papers.list_all())}")
    c.close()
    return 0


def cmd_ingest(args) -> int:
    c = _container()
    from app.services.ingestion import IngestionService

    service = IngestionService(c)
    ok = 0
    for raw in args.files:
        path = Path(raw).expanduser().resolve()
        if not path.exists() or path.suffix.lower() != ".pdf":
            print(f"[skip] 非 PDF 或文件不存在：{raw}")
            continue
        paper_id = uuid.uuid4().hex[:12]
        saved = c.storage.save_upload(paper_id, path.name, path.read_bytes())
        c.papers.create(paper_id, path.stem.replace("_", " "), str(saved))
        try:
            paper = asyncio.run(service.ingest(paper_id))
            print(
                f"[ok] {path.name} -> {paper.paper_id} 图{paper.n_figure} 表{paper.n_table} "
                f"公式{paper.n_formula} 正文{paper.n_text} 分块{paper.n_chunk}"
            )
            ok += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[fail] {path.name}: {exc}")
    print(f"完成：{ok}/{len(args.files)} 篇入库")
    c.close()
    return 0 if ok else 1


def cmd_reindex(args) -> int:
    """按当前分块策略重建索引（不重新解析 PDF、不调用 VLM/LLM）。"""
    c = _container()
    from app.services.ingestion import IngestionService

    service = IngestionService(c)
    if args.paper:
        targets = list(args.paper)
    else:
        targets = [p.paper_id for p in c.papers.list_all() if p.status == "ready"]
    if not targets:
        print("没有可重建的论文（可用 -p 指定 paper_id）")
        c.close()
        return 0

    ok = 0
    for paper_id in targets:
        try:
            n = asyncio.run(service.reindex(paper_id))
            print(f"[ok] {paper_id} -> BM25 {n} 篇文档")
            ok += 1
        except Exception as exc:  # noqa: BLE001 - 单篇失败不阻断其余论文
            print(f"[fail] {paper_id}: {exc}")
    print(f"完成：{ok}/{len(targets)} 篇重建")
    c.close()
    return 0 if ok else 1


def cmd_ask(args) -> int:
    c = _container()
    from app.schemas.chat import ChatRequest
    from app.services.generation import GenerationService

    service = GenerationService(c)
    req = ChatRequest(question=args.question, paper_ids=args.paper)
    resp = asyncio.run(service.answer(req))
    print(f"改写查询：{resp.rewritten_query}")
    print("-" * 60)
    print(resp.answer)
    print("-" * 60)
    print("引用：")
    for cit in resp.citations:
        loc = f"{cit.paper_title} p.{cit.page}"
        if cit.figure_no:
            loc += f" Figure {cit.figure_no}"
        print(f"  {cit.ref} {loc}")
    for stage in resp.stages:
        print(f"  [stage] {stage.name} {stage.elapsed_ms}ms {stage.detail}")
    c.close()
    return 0


def cmd_export_log(args) -> int:
    c = _container()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(c.devlog.export_markdown(limit=args.limit), encoding="utf-8")
    print(f"已导出 {args.limit} 条记录 -> {out}")
    c.close()
    return 0


def main() -> int:
    load_env_file()
    parser = argparse.ArgumentParser(prog="literag", description="学术文献多模态 RAG 研读助手 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="查看运行时能力与库存").set_defaults(func=cmd_info)

    p_ingest = sub.add_parser("ingest", help="导入 PDF 论文")
    p_ingest.add_argument("files", nargs="+")
    p_ingest.set_defaults(func=cmd_ingest)

    p_reindex = sub.add_parser("reindex", help="按当前策略重建分块与索引（不重解析 PDF）")
    p_reindex.add_argument("-p", "--paper", action="append", default=[])
    p_reindex.set_defaults(func=cmd_reindex)

    p_ask = sub.add_parser("ask", help="对论文提问（可选 -p 指定论文）")
    p_ask.add_argument("question")
    p_ask.add_argument("-p", "--paper", action="append", default=[])
    p_ask.set_defaults(func=cmd_ask)

    p_log = sub.add_parser("export-log", help="导出 Prompt 演进日志")
    p_log.add_argument("output")
    p_log.add_argument("--limit", type=int, default=200)
    p_log.set_defaults(func=cmd_export_log)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
