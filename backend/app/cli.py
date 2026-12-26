"""命令行入口：离线导入论文、查看能力、导出 Prompt 日志。

用法（在 backend 目录执行）：
    python -m app.cli info
    python -m app.cli profiles          # 列出命名配置预设（high_quality / fast / debug）
    python -m app.cli capsule <id>       # 查看证据胶囊并重新校验 hash
    python -m app.cli capsule-verify <path>  # 校验外部拿到的胶囊文件是否被改动
    python -m app.cli preview --samples        # 切块预览（看这么切会切成什么样）
    python -m app.cli preview -p <id> --chunk-size 400 --overlap 80 --compare   # A/B 对比
    python -m app.cli obs-report --limit 2000 --out ../data/obs_report.json      # 观测聚合报告
    python -m app.cli -s fast ask "这篇论文的核心方法是什么"
    python -m app.cli freshness        # 数据新鲜度检查 -> data/freshness.json
    python -m app.cli ingest a.pdf b.pdf
    python -m app.cli reindex            # 重建所有 ready 论文的索引
    python -m app.cli reindex -p <paper_id>
    python -m app.cli ask "这篇论文的核心方法是什么"
    python -m app.cli diagnose                 # 差评归因 -> data/failure_diagnosis.json
    python -m app.cli diagnose --llm --limit 20
    python -m app.cli export-log ../docs/PROMPT_LOG_generated.md
"""
from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from pathlib import Path

from app.core.config import load_env_file, reload_settings


def _settings(profile: str = ""):
    """只装配配置、不建适配器：给 capsule 这类纯文件命令用（秒开，不碰向量库）。"""
    settings = reload_settings()
    if profile:
        from app.core.profiles import apply_profile

        settings, _ = apply_profile(settings, profile)
    return settings


def _container(profile: str = ""):
    settings = _settings(profile)
    # 预设来自 .env 的 PROFILE 时，reload_settings 内部已经应用过一遍；
    # CLI 显式 -s 再盖一次。每个预设覆盖同一组键，所以覆盖是确定的、不会串味。
    settings.ensure_dirs()
    from app.core.logging import setup_logging

    setup_logging(settings.LOG_LEVEL, json_output=False)
    from app.services.container import build_container, rebuild_bm25

    c = build_container(settings)
    rebuild_bm25(c)
    return c


def cmd_info(args) -> int:
    c = _container(getattr(args, "profile", ""))
    print("=== Literag 运行时能力 ===")
    for k, v in c.capabilities().items():
        print(f"  {k:14s} {v}")
    print(f"  {'bm25_docs':14s} {c.bm25.count()}")
    print(f"  {'vector_docs':14s} {c.vector.count()}")
    from app.pipelines.index_manifest import build_index_manifest, compare_manifest

    current = build_index_manifest(c.settings, c.embedder.identity())
    compared = compare_manifest(c.vector.read_manifest(), current)
    summary = compared["status"]
    if compared["changed"]:
        summary += f"（漂移：{', '.join(compared['changed'])}）"
    print(f"  {'index_config':14s} {summary}")
    print(f"  {'papers':14s} {len(c.papers.list_all())}")

    # 检索配置指纹：不看这一行，就无法判断两次跑分是不是同一口径
    from app.core.fingerprint import build_config_fingerprint, short_line as fingerprint_line

    print(f"  {'fingerprint':14s} {fingerprint_line(build_config_fingerprint(c.settings))}")

    # 生效的命名配置预设：不看这一段，就分不清「被预设关掉了」与「本来就没开」
    from app.core.config import Settings as _Settings
    from app.core.profiles import PROFILE_KEYS, describe_profile, get_profile, profile_report

    report = profile_report(c.settings)
    if report["name"]:
        print(f"  {'profile':14s} {describe_profile(get_profile(report['name']))}")
        # 与「未应用预设」的 Settings 逐项对比，只打印真的被改掉的那几项
        baseline = _Settings()
        for key in PROFILE_KEYS:
            before, after = getattr(baseline, key, None), getattr(c.settings, key, None)
            if before != after:
                print(f"  {'':14s}   {key}: {before} → {after}")
    else:
        print(f"  {'profile':14s} 默认（未指定 -s / PROFILE，全部按 .env 与代码默认值）")
    c.close()
    return 0


def cmd_profiles(_args) -> int:
    """列出命名配置预设（借鉴 paper-qa 的 -s），不启动任何适配器。"""
    from app.core.profiles import describe_profile, list_profiles

    print("=== Literag 命名配置预设（literag -s <name> ...）===")
    for profile in list_profiles():
        print(f"  {describe_profile(profile)}")
        print(f"  {'':13s} {profile.summary}")
    print("  留空 = 不改任何参数；每个预设覆盖同一组键，所以 .env 与 -s 叠加也不会串味")
    return 0


def cmd_freshness(_args) -> int:
    """数据新鲜度检查（OpenViking freshness 思路）：只告警，不改数据。"""
    from app.pipelines.freshness import aggregate, evaluate_paper, to_dict

    c = _container(getattr(args, "profile", ""))
    all_papers = c.papers.list_all()
    items = []
    for p in all_papers:
        actual = len(c.papers.iter_indexed_chunks(p.paper_id))
        items.append(evaluate_paper(
            paper_id=p.paper_id,
            title=p.title,
            content_hash=p.content_hash,
            recorded_chunks=p.n_chunk,
            actual_chunks=actual,
            vector_points=c.vector.count(),  # 全局点数，仅作上下文展示
            status=p.status,
        ))
    report = aggregate(items)
    data = to_dict(report)
    print("=== Literag 数据新鲜度 ===")
    print(f"  {'overall':14s} {report.overall}")
    print(f"  {'papers':14s} {report.total_papers}（fresh {report.fresh} / stale {report.stale} / pending {report.pending}）")
    for p in data["papers"]:
        print(f"  - {p['paper_id'][:12]:12s} {p['status']:12s} {p['reason']}")
    out = c.settings.DATA_DIR / "freshness.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  报告已写入 {out}")
    c.close()
    return 0 if report.stale == 0 else 1


def cmd_ingest(args) -> int:
    c = _container(getattr(args, "profile", ""))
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
    c = _container(getattr(args, "profile", ""))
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


def _pick_papers(c, selectors: list[str]) -> tuple[list, list[str]]:
    """按 paper_id（全量或前缀）或标题子串选论文，返回 (命中, 问题说明)。

    刻意不「猜」：前缀命中多篇就报歧义并列出候选，而不是默认拿第一篇——
    切块预览是拿来做决定看的，选错论文会让结论整个跑偏。
    """
    all_papers = c.papers.list_all()
    if not selectors:
        ready = [p for p in all_papers if p.status == "ready"]
        if not ready:
            return [], ["没有 ready 状态的论文：先用 `literag ingest <pdf>` 入库"]
        return ready, []

    picked: list = []
    problems: list[str] = []
    by_id = {p.paper_id: p for p in all_papers}
    for raw in selectors:
        sel = (raw or "").strip()
        if not sel:
            continue
        if sel in by_id:
            picked.append(by_id[sel])
            continue
        by_prefix = [p for p in all_papers if p.paper_id.startswith(sel)]
        if len(by_prefix) == 1:
            picked.append(by_prefix[0])
            continue
        by_title = [p for p in all_papers if sel.lower() in (p.title or "").lower()]
        if len(by_title) == 1:
            picked.append(by_title[0])
            continue
        candidates = by_prefix or by_title
        if candidates:
            listing = "、".join(f"{p.paper_id}({(p.title or '')[:28]})" for p in candidates[:5])
            problems.append(f"[歧义] {sel} 命中 {len(candidates)} 篇：{listing}")
        else:
            problems.append(f"[未找到] {sel}（可用 `literag info` 看库存）")
    return picked, problems


def cmd_preview(args) -> int:
    """切块预览 / A/B 对比：入库前先看「这么切会切成什么样」（借鉴 ragvia 的 chunk preview）。"""
    from app.pipelines.chunk_preview import (
        compare_previews,
        format_compare,
        format_preview,
        preview,
    )
    from app.pipelines.chunking import DEFAULT_CHUNK_PARAMS, ChunkParams

    c = _container(getattr(args, "profile", ""))
    papers, problems = _pick_papers(c, args.paper)
    for line in problems:
        print(line)
    if not papers:
        c.close()
        return 2

    base = DEFAULT_CHUNK_PARAMS
    params = ChunkParams(
        child_chars=args.chunk_size if args.chunk_size is not None else base.child_chars,
        child_overlap=args.overlap if args.overlap is not None else base.child_overlap,
        parent_chars=args.parent_chars if args.parent_chars is not None else base.parent_chars,
    )
    if args.compare and params == base:
        print("提示：B 侧参数与 A 侧（当前默认）完全相同，Δ 会全为 0；用 --chunk-size / --overlap 指定 B 侧")

    report: dict = {
        "schema": "literag.chunk_preview.v1",
        "compare": bool(args.compare),
        "params_a": {"child_chars": base.child_chars, "child_overlap": base.child_overlap,
                     "parent_chars": base.parent_chars},
        "params_b": {"child_chars": params.child_chars, "child_overlap": params.child_overlap,
                     "parent_chars": params.parent_chars},
        "papers": [],
    }

    for paper in papers:
        elements = c.papers.list_elements(paper.paper_id, limit=50000)
        if not elements:
            print(f"[skip] {paper.paper_id} 没有解析元素（未解析或解析失败）")
            continue
        result_a = preview(elements, paper.paper_id, paper.title or "", base if args.compare else params)
        entry: dict = {
            "paper_id": paper.paper_id,
            "title": paper.title or "",
            "elements": len(elements),
            "preview": {"params": result_a["params"], "stats": result_a["stats"]},
        }
        print(f"\n=== {'A/B 切块预览' if args.compare else '切块预览'}｜{paper.paper_id} {paper.title[:40]} ===")
        print(f"  原文元素 {len(elements)} 个（正文按句、图/表/公式各算一个单元）")
        for line in format_preview(result_a, label="A（当前默认）" if args.compare else "参数"):
            print(line)
        if args.samples:
            print("  样本块：")
            for s in result_a["samples"]:
                print(f"    - {s['chunk_id']} p.{s['page']} {s['chars']}字｜{s['text'][:100]}")
        if args.compare:
            result_b = preview(elements, paper.paper_id, paper.title or "", params)
            diff = compare_previews(result_a, result_b)
            entry["compare"] = diff
            entry["preview_b"] = {"params": result_b["params"], "stats": result_b["stats"]}
            for line in format_preview(result_b, label="B（本次指定）"):
                print(line)
            for line in format_compare(diff):
                print(line)
        report["papers"].append(entry)

    c.close()
    if not report["papers"]:
        print("没有可预览的论文")
        return 2

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        from datetime import datetime, timezone

        report["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n报告已写入 {out}")
    if args.json:
        from datetime import datetime, timezone

        report.setdefault("generated_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_ask(args) -> int:
    c = _container(getattr(args, "profile", ""))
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
    capsule = resp.evidence_capsule or {}
    if capsule.get("capsule_id"):
        print(f"证据胶囊：{capsule['capsule_id']}（校验 {'通过' if (capsule.get('self_check') or {}).get('ok') else '失败'}）")
        if capsule.get("stored"):
            print(f"  已落盘：{capsule['stored']}")
        print(f"  查看：python -m app.cli capsule {capsule['capsule_id']}")
    c.close()
    return 0


def cmd_capsule(args) -> int:
    """查看已落盘的证据胶囊，并重新校验一遍 hash（只读，不重算检索）。"""
    from app.pipelines.evidence_capsule import capsule_path, load_capsule, verify_capsule

    settings = _settings(getattr(args, "profile", ""))
    capsule = load_capsule(args.capsule_id, settings.DATA_DIR)
    if capsule is None:
        expected = capsule_path(args.capsule_id, settings.DATA_DIR)
        print(f"未找到胶囊 {args.capsule_id}；预期路径：{expected}")
        return 1
    report = verify_capsule(capsule)
    fp = capsule.get("config_fingerprint") or {}
    print(f"=== 证据胶囊 {capsule.get('capsule_id')} ===")
    print(f"  {'schema':16s} {capsule.get('schema')}")
    print(f"  {'question':16s} {capsule.get('question')}")
    print(f"  {'generated_at':16s} {capsule.get('generated_at')}")
    print(f"  {'config_hash':16s} {fp.get('hash', '')}（profile={fp.get('profile') or '默认'}）")
    print(f"  {'capsule_hash':16s} {capsule.get('capsule_hash')}")
    counts = capsule.get("counts") or {}
    kinds = counts.get("by_source_kind") or {}
    print(f"  {'citations':16s} {counts.get('citations', 0)} 条"
          + (f"（{' / '.join(f'{k} {v}' for k, v in sorted(kinds.items()))}）" if kinds else ""))
    for entry in capsule.get("citations") or []:
        loc = f"{entry.get('paper_title') or entry.get('paper_id')} p.{entry.get('page')}"
        if entry.get("figure_no"):
            loc += f" Figure {entry['figure_no']}"
        print(f"  - {entry.get('ref')} {loc}｜{entry.get('citation_hash')}")
        print(f"    {(entry.get('snippet') or '')[:120]}")
    print(f"  [verify] {'PASS' if report['ok'] else 'FAIL'}：重算 {report['checked']} 条 citation_hash"
          + ("，" + str(len(report['mismatched'])) + " 处不匹配" if report["mismatched"] else "，capsule_hash 一致"))
    for item in report["mismatched"]:
        print(f"    ! {item['ref']}.{item['field']} 记录={item['recorded']} 实际={item['actual']}")
    return 0 if report["ok"] else 1


def cmd_capsule_verify(args) -> int:
    """校验任意一份胶囊文件（可用于评审外部拿到的 JSON）。"""
    from app.pipelines.evidence_capsule import loaded_capsule_from_path, verify_capsule

    path = Path(args.path).expanduser().resolve()
    if not path.exists():
        print(f"文件不存在：{path}")
        return 2
    try:
        capsule = loaded_capsule_from_path(path)
    except Exception as exc:  # noqa: BLE001 - 坏 JSON 与校验失败要分开报
        print(f"不是合法 JSON：{exc}")
        return 2
    report = verify_capsule(capsule)
    print(f"=== 校验 {path} ===")
    print(f"  capsule_id   {capsule.get('capsule_id')}")
    print(f"  citations    {report['checked']} 条")
    print(f"  结论         {'PASS 未被改动' if report['ok'] else 'FAIL 有改动或不完整'}")
    for item in report["mismatched"]:
        print(f"  ! {item['ref']}.{item['field']} 记录={item['recorded']} 实际={item['actual']}")
    return 0 if report["ok"] else 1


def cmd_obs_report(args) -> int:
    """聚合结构化观测事件：召回/重排分、token、告警、降级与 bad case。只读不改数据。"""
    from app.core.observability import ObservabilityService, aggregate, format_report

    settings = _settings(getattr(args, "profile", ""))
    service = ObservabilityService(path=settings.obs_path, enabled=False)
    events = service.read(limit=args.limit)
    report = aggregate(events)
    print("\n".join(format_report(report, limit=args.show)))
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  报告已写入 {out}")
    return 0


def cmd_diagnose(args) -> int:
    """把近期差评归入 P01–P12 模式，输出可归档的 JSON 报告。"""
    from app.pipelines.failure_clinic import (
        build_refine_messages, diagnose, diagnose_many, parse_refinement,
    )

    c = _container(getattr(args, "profile", ""))
    records = c.feedback.list_recent(limit=args.limit, rating="down")
    report = diagnose_many(records)

    if args.llm and not c.llm.is_stub and records:
        for item, record in zip(report["items"], records):
            base = diagnose(record)
            try:
                result = asyncio.run(
                    c.llm.chat(
                        build_refine_messages(record, base),
                        temperature=0.0, max_tokens=200, json_mode=True,
                    )
                )
                refined = parse_refinement(result.text, base)
            except Exception as exc:  # noqa: BLE001 - 精修失败回退规则结论
                item["refined_by"] = f"fallback:{type(exc).__name__}"
                continue
            item.update(refined.to_dict())
            item["refined_by"] = result.model
        by_pattern: dict[str, int] = {}
        for item in report["items"]:
            by_pattern[item["primary"]] = by_pattern.get(item["primary"], 0) + 1
        report["by_pattern"] = by_pattern

    out = Path(args.out) if args.out else Path(__file__).resolve().parents[2] / "data" / "failure_diagnosis.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已诊断 {report['total']} 条差评 -> {out}")
    for pattern, count in sorted(report["by_pattern"].items()):
        print(f"  {pattern}: {count}")
    c.close()
    return 0


def cmd_export_log(args) -> int:
    c = _container(getattr(args, "profile", ""))
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(c.devlog.export_markdown(limit=args.limit), encoding="utf-8")
    print(f"已导出 {args.limit} 条记录 -> {out}")
    c.close()
    return 0


# ---- 四项研究辅助命令（借鉴 nature-skills，离线纯计算，不建 container）----
def cmd_evidence_boundary(args) -> int:
    from app.cli_research import cmd_evidence_boundary as impl

    return impl(args)


def cmd_score_papers(args) -> int:
    from app.cli_research import cmd_score_papers as impl

    return impl(args)


def cmd_verify_refs(args) -> int:
    from app.cli_research import cmd_verify_refs as impl

    return impl(args)


def cmd_deep_read(args) -> int:
    from app.cli_research import cmd_deep_read as impl

    return impl(args)


def cmd_writing_review(args) -> int:
    from app.cli_research import cmd_writing_review as impl

    return impl(args)


def cmd_consistency_sweep(args) -> int:
    from app.cli_research import cmd_consistency_sweep as impl

    return impl(args)


def cmd_support_bank(args) -> int:
    from app.cli_research import cmd_support_bank as impl

    return impl(args)


def cmd_manuscript_guard(args) -> int:
    from app.cli_research import cmd_manuscript_guard as impl

    return impl(args)


def cmd_reference_inventory(args) -> int:
    from app.cli_research import cmd_reference_inventory as impl

    return impl(args)


def cmd_literature_review(args) -> int:
    from app.cli_research import cmd_literature_review as impl

    return impl(args)


def cmd_data_analysis(args) -> int:
    from app.cli_research import cmd_data_analysis as impl

    return impl(args)


def cmd_results_validation(args) -> int:
    from app.cli_research import cmd_results_validation as impl

    return impl(args)


def cmd_evidence_ledger(args) -> int:
    from app.cli_research import cmd_evidence_ledger as impl

    return impl(args)


def cmd_plot_data(args) -> int:
    from app.cli_research import cmd_plot_data as impl

    return impl(args)


def cmd_chat_intake(args) -> int:
    from app.cli_research import cmd_chat_intake as impl

    return impl(args)


def cmd_deliver_manuscript(args) -> int:
    from app.cli_research import cmd_deliver_manuscript as impl

    return impl(args)


def cmd_formula_figure(args) -> int:
    from app.cli_research import cmd_formula_figure as impl

    return impl(args)


def cmd_innovation_scan(args) -> int:
    from app.cli_research import cmd_innovation_scan as impl

    return impl(args)


def main() -> int:
    load_env_file()
    from app.core.profiles import PROFILE_NAMES

    parser = argparse.ArgumentParser(prog="literag", description="学术文献多模态 RAG 研读助手 CLI")
    # 命名配置预设（借鉴 paper-qa 的 -s）：全局开关，写在子命令之前，如 `literag -s fast ask "…"`
    parser.add_argument(
        "-s", "--profile", default="", metavar="NAME",
        help=f"命名配置预设：{' / '.join(PROFILE_NAMES)}（留空=不改任何参数）",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="查看运行时能力与库存").set_defaults(func=cmd_info)
    sub.add_parser("profiles", help="列出命名配置预设与生效参数").set_defaults(func=cmd_profiles)

    p_capsule = sub.add_parser("capsule", help="查看已落盘的证据胶囊并重新校验")
    p_capsule.add_argument("capsule_id")
    p_capsule.set_defaults(func=cmd_capsule)

    p_capsule_verify = sub.add_parser("capsule-verify", help="校验证据胶囊文件是否被改动")
    p_capsule_verify.add_argument("path")
    p_capsule_verify.set_defaults(func=cmd_capsule_verify)
    sub.add_parser("freshness", help="数据新鲜度检查（只告警不改数据）").set_defaults(func=cmd_freshness)

    p_ingest = sub.add_parser("ingest", help="导入 PDF 论文")
    p_ingest.add_argument("files", nargs="+")
    p_ingest.set_defaults(func=cmd_ingest)

    p_reindex = sub.add_parser("reindex", help="按当前策略重建分块与索引（不重解析 PDF）")
    p_reindex.add_argument("-p", "--paper", action="append", default=[])
    p_reindex.set_defaults(func=cmd_reindex)

    p_preview = sub.add_parser("preview", help="切块预览 / A/B 对比（跑真实分块器，不写索引）")
    p_preview.add_argument("-p", "--paper", action="append", default=[],
                           help="paper_id（或前缀）/ 标题子串；留空＝所有 ready 论文")
    p_preview.add_argument("--chunk-size", type=int, default=None, help="子块字符上限（默认 620）")
    p_preview.add_argument("--overlap", type=int, default=None, help="子块末句 overlap 字符（默认 93，上限为半个块长）")
    p_preview.add_argument("--parent-chars", type=int, default=None, help="父块字符上限（默认 2400）")
    p_preview.add_argument("--compare", action="store_true", help="A（当前默认）对 B（--chunk-size/--overlap）")
    p_preview.add_argument("--samples", action="store_true", help="打印前几个块，直观看切法")
    p_preview.add_argument("--json", action="store_true", help="把完整报告打到 stdout")
    p_preview.add_argument("--out", default="", help="把报告写成 JSON 文件（如 ../data/chunk_review.json）")
    p_preview.set_defaults(func=cmd_preview)

    p_ask = sub.add_parser("ask", help="对论文提问（可选 -p 指定论文）")
    p_ask.add_argument("question")
    p_ask.add_argument("-p", "--paper", action="append", default=[])
    p_ask.set_defaults(func=cmd_ask)

    p_obs = sub.add_parser("obs-report", help="链路可观测性聚合报告（告警/降级/bad case）")
    p_obs.add_argument("--limit", type=int, default=2000, help="最多读取多少条事件")
    p_obs.add_argument("--show", type=int, default=20, help="最多打印多少条明细")
    p_obs.add_argument("--out", default="", help="把完整聚合结果写成 JSON")
    p_obs.set_defaults(func=cmd_obs_report)

    p_diag = sub.add_parser("diagnose", help="Bad Case 归因（P01–P12 失败模式）")
    p_diag.add_argument("--limit", type=int, default=100)
    p_diag.add_argument("--out", default="")
    p_diag.add_argument("--llm", action="store_true", help="模型可用时精修归因；失败自动回退规则结论")
    p_diag.set_defaults(func=cmd_diagnose)

    p_log = sub.add_parser("export-log", help="导出 Prompt 演进日志")
    p_log.add_argument("output")
    p_log.add_argument("--limit", type=int, default=200)
    p_log.set_defaults(func=cmd_export_log)

    # ---- 研究辅助：借鉴 nature-skills 的四项机制 ----
    p_eb = sub.add_parser("evidence-boundary", help="证据边界审查：结论是否被证据支撑、有无过度宣称")
    p_eb.add_argument("--claims", help="结论文本（直接传）")
    p_eb.add_argument("--claims-file", help="结论文本文件（与 --claims 二选一）")
    p_eb.add_argument("--evidence", required=True, help="证据原文文件")
    p_eb.add_argument("--out", default="", help="报告 JSON 路径")
    p_eb.set_defaults(func=cmd_evidence_boundary)

    p_sp = sub.add_parser("score-papers", help="文献六维评分（30→5 粗筛，主题分<10 一票否决）")
    p_sp.add_argument("input", help="论文信号 JSON（数组或 {papers:[...]}）")
    p_sp.add_argument("--out", default="", help="评分报告 JSON 路径")
    p_sp.set_defaults(func=cmd_score_papers)

    p_vr = sub.add_parser("verify-refs", help="参考文献元数据核验（默认离线，--online 查 Crossref）")
    p_vr.add_argument("input", help="参考文献 JSON（数组或 {references:[...]}）")
    p_vr.add_argument("--online", action="store_true", help="联网查 Crossref（断网自动降级离线结论）")
    p_vr.add_argument("--out", default="", help="核验报告 JSON 路径")
    p_vr.set_defaults(func=cmd_verify_refs)

    p_dr = sub.add_parser("deep-read", help="深读协议结构化检查（重建清单/承重判断/公式检查）")
    p_dr.add_argument("body", help="论文正文文件")
    p_dr.add_argument("--component", default="", help="要判承重的组件名，逗号分隔")
    p_dr.add_argument("--out", default="", help="检查报告 JSON 路径")
    p_dr.set_defaults(func=cmd_deep_read)

    p_wr = sub.add_parser("writing-review", help="Nature 写作规范检查（主张校准/hedge 对齐/证据链/数值精度）")
    p_wr.add_argument("text", help="待检查文本文件（答案/研读报告/文档段落）")
    p_wr.add_argument("--evidence", default="", help="可选：证据原文文件，提供则做 hedge 对齐检查")
    p_wr.add_argument("--require-chain", action="store_true", help="把证据链五环缺失也算发现")
    p_wr.add_argument("--out", default="", help="检查报告 JSON 路径")
    p_wr.set_defaults(func=cmd_writing_review)

    p_cs = sub.add_parser("consistency-sweep", help="项目文档一致性扫描（术语变体/数值精度/等值单位）")
    p_cs.add_argument("paths", nargs="+", help="待扫描的文档文件（Markdown/TeX/纯文本）")
    p_cs.add_argument("--term-group", action="append", default=[], metavar="NAME=写法1|写法2",
                      help="补充项目专用术语组，可重复")
    p_cs.add_argument("--no-default-term-groups", action="store_true",
                      help="关闭内置术语组（this study/... 与 standard deviation/SD/Std）")
    p_cs.add_argument("--json", action="store_true", help="把完整结果打到 stdout")
    p_cs.add_argument("--fail-on-findings", action="store_true", help="有待核对项时返回退出码 1")
    p_cs.add_argument("--out", default="", help="把结果写成 JSON 文件")
    p_cs.set_defaults(func=cmd_consistency_sweep)

    # ---- 科研证据基础设施：支持库 / 导出守卫 / 参考文献清单 ----
    p_sb = sub.add_parser("support-bank", help="主张—证据支持库生成与校验（来源身份去重）")
    p_sb.add_argument("--answer", help="答案 / 研读笔记文本文件")
    p_sb.add_argument("--evidence", help="证据原文文件（每行一条 [E*] 证据块）")
    p_sb.add_argument("--sources", default="", help="可选：E 编号到文献字符串的映射 JSON")
    p_sb.add_argument("--citations", default="", help="可选：Citation 列表 JSON（含 ref / snippet）")
    p_sb.add_argument("--verify", default="", help="校验已有支持库 JSON（错误返回退出码 1）")
    p_sb.add_argument("--json", action="store_true", help="把完整结果打到 stdout")
    p_sb.add_argument("--out", default="", help="写出支持库 JSON 路径")
    p_sb.add_argument("--report-md", default="", help="写出 Markdown 报告路径")
    p_sb.set_defaults(func=cmd_support_bank)

    p_mg = sub.add_parser("manuscript-guard", help="导出稿件结构守卫（引用悬空 / 公式 / 环境 / 占位符）")
    p_mg.add_argument("file", help="待检查稿件文件（Markdown / Word 导出文本 / LaTeX）")
    p_mg.add_argument("--evidence", default="", help="可选：证据文件，用于检查 [E*] 引用悬空")
    p_mg.add_argument("--bib", default="", help="可选：BibTeX 文件，用于检查 \\cite 键")
    p_mg.add_argument("--json", action="store_true", help="把完整结果打到 stdout")
    p_mg.add_argument("--out", default="", help="写出检查报告 JSON 路径")
    p_mg.add_argument("--report-md", default="", help="写出 Markdown 报告路径")
    p_mg.set_defaults(func=cmd_manuscript_guard)

    p_ri = sub.add_parser("reference-inventory", help="参考文献清单索引（去重 + 离线字段核验）")
    p_ri.add_argument("file", help="BibTeX (.bib) 或参考文献 JSON")
    p_ri.add_argument("--json", action="store_true", help="把完整结果打到 stdout")
    p_ri.add_argument("--out", default="", help="写出清单 JSON 路径")
    p_ri.add_argument("--report-md", default="", help="写出 source_index.md 路径")
    p_ri.set_defaults(func=cmd_reference_inventory)

    p_lr = sub.add_parser("literature-review", help="审阅文献：证据锚点 + 来源去重 + 分歧提示")
    p_lr.add_argument("--question", required=True, help="研究问题")
    p_lr.add_argument("--evidence", action="append", required=True, help="证据文件（可重复）")
    p_lr.add_argument("--sources", default="", help="可选：E 编号到文献字符串的映射 JSON")
    p_lr.add_argument("--json", action="store_true")
    p_lr.add_argument("--out", default="")
    p_lr.add_argument("--report-md", default="")
    p_lr.set_defaults(func=cmd_literature_review)

    p_da = sub.add_parser("data-analysis", help="数据分析：描述统计与分组对比（不做推断检验）")
    p_da.add_argument("file", help="CSV / TSV / JSON 表格文件")
    p_da.add_argument("--group-by", default="")
    p_da.add_argument("--value-column", default="")
    p_da.add_argument("--unit", default="")
    p_da.add_argument("--baseline", default="")
    p_da.add_argument("--json", action="store_true")
    p_da.add_argument("--out", default="")
    p_da.add_argument("--report-md", default="")
    p_da.set_defaults(func=cmd_data_analysis)

    p_rv = sub.add_parser("results-validation", help="Results-as-Validation 表校验")
    p_rv.add_argument("file", help="含结果映射表的 Markdown 文件")
    p_rv.add_argument("--json", action="store_true")
    p_rv.add_argument("--out", default="")
    p_rv.set_defaults(func=cmd_results_validation)

    p_el = sub.add_parser("evidence-ledger", help="科学证据台账校验（S/C/N/M/O/R）")
    p_el.add_argument("file", help="台账 JSON 文件")
    p_el.add_argument("--phase", choices=("planning", "final"), default="planning")
    p_el.add_argument("--json", action="store_true")
    p_el.add_argument("--out", default="")
    p_el.add_argument("--report-md", default="")
    p_el.set_defaults(func=cmd_evidence_ledger)

    p_pd = sub.add_parser("plot-data", help="绘制可编辑 SVG 科学图并生成图表故事与图注")
    p_pd.add_argument("--analysis", default="", help="data-analysis 生成的 JSON")
    p_pd.add_argument("--data", default="", help="原始 CSV / TSV / JSON 表格")
    p_pd.add_argument("--group-by", default="")
    p_pd.add_argument("--value-column", default="")
    p_pd.add_argument("--x", required=True, help="横轴字段")
    p_pd.add_argument("--y", required=True, help="纵轴数值字段")
    p_pd.add_argument("--err", default="", help="误差半宽字段（样本标准差）")
    p_pd.add_argument("--kind", choices=("bar", "line", "scatter"), default="bar")
    p_pd.add_argument("--panel", default="A")
    p_pd.add_argument("--title", default="")
    p_pd.add_argument("--figure-id", default="figure1")
    p_pd.add_argument("--label", default="fig:1")
    p_pd.add_argument("--question", required=True, help="科学问题")
    p_pd.add_argument("--claim", required=True, help="主主张")
    p_pd.add_argument("--conclusion", required=True, help="预期结论")
    p_pd.add_argument("--boundary", required=True, help="主张边界")
    p_pd.add_argument("--results-unit", default="4.1", help="逗号分隔的 Results 单元名")
    p_pd.add_argument("--out", default="", help="SVG 输出路径")
    p_pd.add_argument("--story-out", default="")
    p_pd.add_argument("--caption-out", default="")
    p_pd.add_argument("--json", action="store_true")
    p_pd.set_defaults(func=cmd_plot_data)

    p_ff = sub.add_parser("formula-figure", help="公式机制图解：按公式/机制用示例数值确定性生成可编辑 SVG")
    p_ff.add_argument("--formula", default="", help="公式，如 \"f = r + a * (d - r)\"")
    p_ff.add_argument("--mechanism", default="",
                      choices=("", "residual_gate", "weighted_update", "triplet_margin",
                               "masked_attention", "topk_routing", "distance_selection",
                               "local_filter", "generic_expression"),
                      help="显式机制（留空按公式结构自动识别）")
    p_ff.add_argument("--values", default="", help="标量/向量示例值：JSON 对象或 k=v; k=v")
    p_ff.add_argument("--spec", default="", help="结构型机制的输入规格 JSON（如 scores/values/points/kernel）")
    p_ff.add_argument("--title", default="")
    p_ff.add_argument("--out", default="", help="SVG 输出路径")
    p_ff.add_argument("--caption-out", default="")
    p_ff.add_argument("--json-out", default="")
    p_ff.add_argument("--json", action="store_true")
    p_ff.set_defaults(func=cmd_formula_figure)

    p_is = sub.add_parser("innovation-scan", help="创新点线索扫描：候选创新点 + 方法图草稿 + 复核清单")
    p_is.add_argument("--input", default="", help="方法描述 Markdown / 文本文件")
    p_is.add_argument("--text", default="", help="直接传入方法描述文本")
    p_is.add_argument("--formulas", default="", help="公式文件（每行一条）或 JSON 数组")
    p_is.add_argument("--ablations", default="", help="消融 JSON：[{component, metric, baseline, variant, higher_is_better}]")
    p_is.add_argument("--evidence", default="", help="证据块文件（每行一条，[E1] 开头）")
    p_is.add_argument("--title", default="")
    p_is.add_argument("--out", default="", help="JSON 输出路径")
    p_is.add_argument("--report-md", default="", help="Markdown 报告输出路径")
    p_is.add_argument("--json", action="store_true")
    p_is.set_defaults(func=cmd_innovation_scan)

    p_ci = sub.add_parser("chat-intake", help="聊天提交解析与缺失决策追问")
    p_ci.add_argument("message", nargs="?", default="")
    p_ci.add_argument("--current", default="", help="已有 intake JSON")
    p_ci.add_argument("--json", action="store_true")
    p_ci.add_argument("--out", default="")
    p_ci.set_defaults(func=cmd_chat_intake)

    p_dm = sub.add_parser("deliver-manuscript", help="组装可编辑稿件包（md/docx/svg/zip + 哈希收据）")
    p_dm.add_argument("--intake", required=True, help="intake JSON 或聊天提交文本")
    p_dm.add_argument("--sections", required=True, help="章节列表 JSON（含 heading / body）")
    p_dm.add_argument("--evidence", default="")
    p_dm.add_argument("--support-bank", default="")
    p_dm.add_argument("--results-validation", default="")
    p_dm.add_argument("--evidence-ledger", default="")
    p_dm.add_argument("--literature-review", default="")
    p_dm.add_argument("--figure-story", default="")
    p_dm.add_argument("--figure-svg", default="")
    p_dm.add_argument("--figure-caption", default="")
    p_dm.add_argument("--references", default="")
    p_dm.add_argument("--out-dir", default="delivery")
    p_dm.add_argument("--package", default="literag_manuscript")
    p_dm.add_argument("--json", action="store_true")
    p_dm.set_defaults(func=cmd_deliver_manuscript)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
