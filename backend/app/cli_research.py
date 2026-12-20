"""研究辅助 CLI 命令：四项借鉴机制的薄封装。

四个命令都是离线纯计算，不建 container、不碰向量库、不联网（除非显式 --online）。
放在独立模块避免在 cli.py 里堆 250 行；由 cli.py 注册 argparse 子命令。

命令：
  evidence-boundary  证据边界审查（结论 vs 证据）
  score-papers       文献六维评分（30→5 粗筛）
  verify-refs        参考文献元数据核验（离线 + 可选 Crossref）
  deep-read          深读协议结构化检查
  writing-review     Nature 写作规范检查（主张校准 / hedge 对齐 / 证据链 / 数值精度）
  consistency-sweep  项目文档一致性扫描（术语变体 / 数值精度 / 等值单位）
"""
from __future__ import annotations

import json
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
