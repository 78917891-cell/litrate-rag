"""研究辅助 CLI 命令：离线纯计算机制的薄封装。

所有命令都不建 container、不碰向量库、不联网（除非显式 --online）。
放在独立模块避免在 cli.py 里堆 250 行；由 cli.py 注册 argparse 子命令。

命令：
  evidence-boundary   证据边界审查（结论 vs 证据）
  score-papers        文献六维评分（30→5 粗筛）
  verify-refs         参考文献元数据核验（离线 + 可选 Crossref）
  deep-read           深读协议结构化检查
  writing-review      Nature 写作规范检查（主张校准 / hedge 对齐 / 证据链 / 数值精度）
  consistency-sweep   项目文档一致性扫描（术语变体 / 数值精度 / 等值单位）
  support-bank        主张—证据支持库生成与校验（来源身份去重）
  manuscript-guard    导出稿件结构守卫（引用悬空 / 公式 / 环境 / 占位符）
  reference-inventory 参考文献清单索引（去重 + 离线字段核验）
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def _read_text(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"文件不存在：{p}")
    return p.read_text(encoding="utf-8")


def _emit(data: dict, out: str = "") -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
        print(f"已写出 {p}")
    else:
        print(text)


def cmd_evidence_boundary(args) -> int:
    from app.pipelines.evidence_boundary import review_boundary

    claims = args.claims if args.claims is not None else _read_text(args.claims_file)
    evidence = _read_text(args.evidence)
    report = review_boundary(claims, evidence)
    print(f"证据边界审查：{len(report.findings)} 项发现，整体严重度 {report.overall_severity}")
    for f in report.findings:
        print(f"  [{f.severity}] {f.dimension}: {f.detail}")
    _emit(report.to_dict(), args.out)
    return 0


def cmd_score_papers(args) -> int:
    from app.pipelines.paper_scoring import PaperSignals, rank_papers

    raw = json.loads(_read_text(args.input))
    items = raw if isinstance(raw, list) else raw.get("papers", [])
    signals = [PaperSignals(**{k: v for k, v in item.items() if k in PaperSignals.__dataclass_fields__})
               for item in items]
    ranked = rank_papers(signals)
    print(f"六维评分：{len(ranked)} 篇，一票否决 {sum(p.gate == 'rejected' for p in ranked)} 篇")
    for p in ranked:
        print(f"  [{p.gate}] {p.paper_id or p.title}: {p.total}/100  {p.rationale}")
    _emit({"version": ranked[0].version if ranked else "paper-scoring-lex-v1",
           "papers": [p.to_dict() for p in ranked]}, args.out)
    return 0


def cmd_verify_refs(args) -> int:
    from app.pipelines.ref_verifier import verify_crossref, verify_offline

    raw = json.loads(_read_text(args.input))
    items = raw if isinstance(raw, list) else raw.get("references", [])
    results = []
    for item in items:
        r = verify_offline(
            key=item.get("key", ""), title=item.get("title", ""),
            authors=item.get("authors", ""), year=str(item.get("year", "")),
            doi=item.get("doi", ""), pages=item.get("pages", ""),
        )
        if args.online and r.issues is not None and item.get("doi"):
            try:
                import urllib.request
                url = f"https://api.crossref.org/works/{item['doi']}"
                req = urllib.request.Request(url, headers={"User-Agent": "Literag/1.0 (mailto:review@example.com)"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    cr = json.load(resp).get("message", {})
                r = verify_crossref(r, item["doi"], cr)
            except Exception as exc:
                print(f"[WARN] Crossref 查询失败（{type(exc).__name__}），保留离线结论：", file=sys.stderr)
        results.append(r.to_dict())
    counts: dict[str, int] = {}
    for r in results:
        counts[r["confidence"]] = counts.get(r["confidence"], 0) + 1
    print("参考文献核验：", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    _emit({"source": "crossref" if args.online else "offline", "results": results}, args.out)
    return 0


def cmd_deep_read(args) -> int:
    from app.pipelines.deep_reading import build_deep_reading_report

    body = _read_text(args.body)
    components = [c.strip() for c in args.component.split(",") if c.strip()] if args.component else []
    report = build_deep_reading_report(body, components)
    print(f"深读检查：重建清单 {len(report.reconstruction)} 项、"
          f"承重判断 {len(report.load_bearing)} 项、公式检查 {len(report.formula_checks)} 项")
    for c in report.reconstruction:
        print(f"  [{c.status}] {c.name}")
    for v in report.load_bearing:
        print(f"  [{v.verdict}] {v.component}")
    _emit(report.to_dict(), args.out)
    return 0


def cmd_writing_review(args) -> int:
    from app.pipelines.nature_writing import review_writing

    text = _read_text(args.text)
    evidence = _read_text(args.evidence) if getattr(args, "evidence", "") else None
    report = review_writing(text, evidence=evidence, require_chain=bool(args.require_chain))
    chain = " / ".join(f"{k}={v}" for k, v in report.chain_status.items())
    print(f"写作规范检查：{len(report.findings)} 项发现；证据链 {chain}")
    for f in report.findings:
        print(f"  [{f.severity}] {f.code}: {f.detail}")
    _emit(report.to_dict(), args.out)
    return 0


def cmd_consistency_sweep(args) -> int:
    from app.pipelines.doc_consistency import (
        DEFAULT_TERM_GROUPS,
        DOC_CONSISTENCY_VERSION,
        parse_term_group,
        run_consistency_checks,
    )

    sources = {
        str(p): Path(p).read_text(encoding="utf-8", errors="replace")
        for p in args.paths
    }
    groups: dict[str, tuple[str, ...]] = {} if args.no_default_term_groups else dict(DEFAULT_TERM_GROUPS)
    for raw in getattr(args, "term_group", None) or []:
        try:
            name, variants = parse_term_group(raw)
        except ValueError as exc:
            raise SystemExit(f"--term-group 非法：{exc}") from exc
        groups[name] = variants

    findings = run_consistency_checks(sources, groups)
    payload = {
        "version": DOC_CONSISTENCY_VERSION,
        "files": list(sources),
        "findings": [f.to_dict() for f in findings],
    }
    if args.out:
        _emit(payload, args.out)
    elif getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"文档一致性扫描：{len(sources)} 个文件，{len(findings)} 项待核对（警告不代表必须改写）")
        for f in findings:
            print(f"  [{f.code}] {f.message}")
            for e in f.evidence[:3]:
                print(f"    {e}")
    return 1 if findings and getattr(args, "fail_on_findings", False) else 0


# ---- 科研证据基础设施命令（离线纯计算，不建 container）----
def cmd_support_bank(args) -> int:
    from app.pipelines.support_bank import (
        SUPPORT_BANK_VERSION,
        build_support_bank,
        render_markdown,
        verify_support_bank,
    )

    if getattr(args, "verify", ""):
        payload = json.loads(_read_text(args.verify))
        bank = payload.get("bank", payload) if isinstance(payload, dict) else payload
        findings = verify_support_bank(bank)
        errors = sum(1 for f in findings if f.severity == "error")
        print(f"支持库校验：{len(findings)} 项发现（错误 {errors} / 警告 {len(findings) - errors}）")
        for f in findings:
            print(f"  [{f.severity}] {f.code}" + (f" (行 {f.row})" if f.row else "") + f": {f.detail}")
        if getattr(args, "report_md", ""):
            Path(args.report_md).write_text(render_markdown(bank, findings), encoding="utf-8")
            print(f"已写出 {args.report_md}")
        return 1 if errors else 0

    answer = _read_text(args.answer)
    evidence = _read_text(args.evidence)
    blocks = [line.strip() for line in evidence.splitlines() if line.strip()]
    sources = json.loads(_read_text(args.sources)) if getattr(args, "sources", "") else None
    citations = json.loads(_read_text(args.citations)) if getattr(args, "citations", "") else None
    bank = build_support_bank(answer, blocks, sources=sources, citations=citations)
    findings = verify_support_bank(bank)
    errors = sum(1 for f in findings if f.severity == "error")
    stats = bank["stats"]
    print(
        f"支持库生成：{stats['claims']} 条主张 / {stats['unique_sources']} 个唯一来源；"
        f"支撑 {stats['supported']}、部分 {stats['partial']}、未支撑 {stats['unsupported']}；"
        f"自检错误 {errors} / 警告 {len(findings) - errors}"
    )
    if getattr(args, "json", False):
        print(json.dumps({"bank": bank, "findings": [f.to_dict() for f in findings]},
                         ensure_ascii=False, indent=2))
    elif getattr(args, "out", ""):
        _emit({"version": SUPPORT_BANK_VERSION, "bank": bank,
               "findings": [f.to_dict() for f in findings]}, args.out)
    if getattr(args, "report_md", ""):
        Path(args.report_md).write_text(render_markdown(bank, findings), encoding="utf-8")
        print(f"已写出 {args.report_md}")
    return 1 if errors else 0


def cmd_manuscript_guard(args) -> int:
    from app.pipelines.manuscript_guard import (
        MANUSCRIPT_GUARD_VERSION,
        render_markdown,
        run_guards,
    )
    from app.pipelines.reference_inventory import parse_bibtex

    text = _read_text(args.file)
    evidence_refs = None
    if getattr(args, "evidence", ""):
        evidence_refs = set(re.findall(r"\[E?(\d{1,2})\]", _read_text(args.evidence)))
    bib_keys = None
    if getattr(args, "bib", ""):
        bib_keys = {item["key"] for item in parse_bibtex(_read_text(args.bib)) if item["key"]}
    findings = run_guards(text, evidence_refs=evidence_refs, bib_keys=bib_keys)
    errors = sum(1 for f in findings if f.severity == "error")
    print(f"导出守卫：{len(findings)} 项发现（错误 {errors} / 警告 {len(findings) - errors}）")
    for f in findings:
        print(f"  [{f.severity}] {f.check}" + (f" (第 {f.line} 行)" if f.line else "") + f": {f.message}")
    payload = {"version": MANUSCRIPT_GUARD_VERSION,
               "findings": [f.to_dict() for f in findings]}
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(payload, args.out)
    if getattr(args, "report_md", ""):
        Path(args.report_md).write_text(render_markdown(findings), encoding="utf-8")
        print(f"已写出 {args.report_md}")
    return 1 if errors else 0


def cmd_reference_inventory(args) -> int:
    from app.pipelines.reference_inventory import (
        REFERENCE_INVENTORY_VERSION,
        build_inventory,
        parse_bibtex,
        render_markdown,
    )

    raw = _read_text(args.file)
    if args.file.lower().endswith(".json"):
        data = json.loads(raw)
        entries = data if isinstance(data, list) else data.get("references", [])
    else:
        entries = parse_bibtex(raw)
    inventory = build_inventory(entries)
    stats = inventory["stats"]
    print(
        f"参考文献清单：输入 {stats['input']} 条 / 去重 {stats['unique']} 条 / "
        f"重复 {stats['duplicates']} 条 / 字段不全 {stats['incomplete']} 条"
    )
    payload = {"version": REFERENCE_INVENTORY_VERSION, **inventory}
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(payload, args.out)
    if getattr(args, "report_md", ""):
        Path(args.report_md).write_text(render_markdown(inventory), encoding="utf-8")
        print(f"已写出 {args.report_md}")
    return 0
