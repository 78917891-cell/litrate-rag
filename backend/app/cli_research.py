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
    return p.read_text(encoding="utf-8-sig")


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


def cmd_literature_review(args) -> int:
    from app.pipelines.research_analysis import render_literature_review_md, review_literature

    blocks = [_read_text(p) for p in args.evidence]
    sources = json.loads(_read_text(args.sources)) if getattr(args, "sources", "") else None
    review = review_literature(args.question, blocks, sources=sources)
    s = review["stats"]
    print(
        f"文献审阅：{s['finding_count']} 条发现 / {review['sources']['unique_identities']} 个唯一来源；"
        f"支撑 {s['supported']}、部分 {s['partial']}、未支撑 {s['unsupported']}；分歧 {s['conflict_count']} 项"
    )
    if getattr(args, "json", False):
        print(json.dumps(review, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(review, args.out)
    if getattr(args, "report_md", ""):
        p = Path(args.report_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_literature_review_md(review), encoding="utf-8")
        print(f"已写出 {p}")
    return 0


def cmd_data_analysis(args) -> int:
    from app.pipelines.research_analysis import analyze_table, render_analysis_md

    analysis = analyze_table(
        _read_text(args.file),
        group_by=getattr(args, "group_by", None),
        value_column=getattr(args, "value_column", None),
        unit=getattr(args, "unit", ""),
        baseline=getattr(args, "baseline", None),
    )
    print(
        f"数据分析：{analysis['row_count']} 行 / {len(analysis['columns'])} 列；"
        f"数值列 {len(analysis['numeric_columns'])} 个；分组对比 {len(analysis['comparison'])} 条"
    )
    if getattr(args, "json", False):
        print(json.dumps(analysis, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(analysis, args.out)
    if getattr(args, "report_md", ""):
        p = Path(args.report_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_analysis_md(analysis), encoding="utf-8")
        print(f"已写出 {p}")
    return 0


def cmd_results_validation(args) -> int:
    from app.pipelines.research_analysis import validate_results_table

    result = validate_results_table(_read_text(args.file))
    print(
        f"结果映射校验：{'PASS' if result['ok'] else 'FAIL'}；"
        f"{result['row_count']} 行 / 已映射 {result['mapped_rows']} 行；"
        f"错误 {len(result['findings'])} / 警告 {len(result['warnings'])}"
    )
    for item in result["findings"]:
        print(f"  [error] {item}")
    for item in result["warnings"]:
        print(f"  [warning] {item}")
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(result, args.out)
    return 0 if result["ok"] else 1


def cmd_evidence_ledger(args) -> int:
    from app.pipelines.research_analysis import render_ledger_check_md, validate_evidence_ledger

    payload = json.loads(_read_text(args.file))
    ledger = payload.get("ledger", payload) if isinstance(payload, dict) else payload
    result = validate_evidence_ledger(ledger, phase=args.phase)
    print(
        f"科学证据台账：{'PASS' if result['ok'] else 'FAIL'}（{result['phase']}）；"
        f"有效链接 {result['linked_records']} / 终态记录 {result['verified_records']}；"
        f"问题 {len(result['findings'])} 项"
    )
    for item in result["findings"]:
        print(f"  [error] {item}")
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(result, args.out)
    if getattr(args, "report_md", ""):
        p = Path(args.report_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_ledger_check_md(result), encoding="utf-8")
        print(f"已写出 {p}")
    return 0 if result["ok"] else 1


def cmd_plot_data(args) -> int:
    from app.pipelines.research_analysis import analyze_table
    from app.pipelines.scientific_figures import (
        build_figure_story,
        render_figure_caption,
        render_scientific_svg,
        validate_figure_story,
    )

    if getattr(args, "analysis", ""):
        analysis = json.loads(_read_text(args.analysis))
    else:
        analysis = analyze_table(
            _read_text(args.data),
            group_by=getattr(args, "group_by", None),
            value_column=getattr(args, "value_column", None),
        )
    figure = render_scientific_svg(
        analysis,
        x_field=args.x,
        y_field=args.y,
        err_field=getattr(args, "err", None),
        kind=args.kind,
        panel_id=args.panel,
        title=args.title,
        claim_boundary=args.boundary,
    )
    story = build_figure_story(
        analysis,
        figure_id=args.figure_id,
        label=args.label,
        scientific_question=args.question,
        claim=args.claim,
        intended_conclusion=args.conclusion,
        claim_boundary=args.boundary,
        results_units=[u.strip() for u in args.results_unit.split(",") if u.strip()],
        hero_panel=args.panel,
        source_data=figure["data_sha256"],
    )
    caption = render_figure_caption(story, figure, analysis)
    check = validate_figure_story(story, asset_sha256=figure["sha256"],
                                 declared_asset_sha256=figure["sha256"])
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(figure["svg"], encoding="utf-8")
        print(f"已写出 {p}")
    if getattr(args, "story_out", ""):
        _emit(story, args.story_out)
    if getattr(args, "caption_out", ""):
        p = Path(args.caption_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(caption, encoding="utf-8")
        print(f"已写出 {p}")
    print(
        f"科学数据绘图：{figure['kind']} / n={figure['n']} / 单位 {figure['unit']}；"
        f"故事契约 {'PASS' if check['ok'] else 'FAIL'}；SVG sha256={figure['sha256'][:12]}"
    )
    if getattr(args, "json", False):
        print(json.dumps({"figure": {k: v for k, v in figure.items() if k != "svg"},
                          "story": story, "caption": caption, "check": check},
                         ensure_ascii=False, indent=2))
    return 0 if check["ok"] else 1


def cmd_chat_intake(args) -> int:
    from app.pipelines.manuscript_delivery import parse_chat_intake

    current = json.loads(_read_text(args.current)) if getattr(args, "current", "") else None
    state = parse_chat_intake(args.message or "", current=current)
    print(f"聊天提交解析：{'完整' if state['complete'] else '待补充'}；缺失 {state['missing_fields']}")
    for q in state["questions"]:
        print(f"  ? {q}")
    if getattr(args, "json", False):
        print(json.dumps(state, ensure_ascii=False, indent=2))
    if getattr(args, "out", ""):
        _emit(state, args.out)
    return 0 if state["complete"] else 2


def cmd_deliver_manuscript(args) -> int:
    from app.pipelines.manuscript_delivery import assemble_manuscript, parse_chat_intake

    raw_intake = _read_text(args.intake)
    try:
        parsed = json.loads(raw_intake)
        intake = parsed.get("intake", parsed) if isinstance(parsed, dict) else parsed
    except json.JSONDecodeError:
        intake = parse_chat_intake(raw_intake)["intake"]
    sections = json.loads(_read_text(args.sections))
    kwargs = {"sections": sections, "output_dir": args.out_dir, "package_name": args.package}
    for attr, key in (
        ("evidence", "evidence_blocks"), ("support_bank", "support_bank"),
        ("results_validation", "results_validation"), ("evidence_ledger", "evidence_ledger"),
        ("literature_review", "literature_review"), ("figure_story", "figure_story"),
        ("references", "references"),
    ):
        p = getattr(args, attr, "")
        if p:
            kwargs[key] = json.loads(_read_text(p))
    for attr, key in (("figure_svg", "figure_svg"), ("figure_caption", "figure_caption")):
        p = getattr(args, attr, "")
        if p:
            kwargs[key] = _read_text(p)
    result = assemble_manuscript(intake, **kwargs)
    if not result["ok"]:
        print(f"可编辑稿件交付阻断（{result['stage']}）：")
        for item in result["findings"]:
            print(f"  [error] {item}")
        if getattr(args, "json", False):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    print(
        f"可编辑稿件交付：PASS；{len(result['files'])} 个文件；"
        f"ZIP sha256={result['zip_sha256'][:12]}；警告 {len(result['warnings'])}"
    )
    print(f"  {result['zip_path']}")
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _parse_mapping(raw: str, *, label: str = "参数") -> dict:
    """解析 JSON 对象或 k=v; k=v 文本为字典。"""
    text = (raw or "").strip()
    if not text:
        return {}
    p = Path(text)
    if p.exists() and p.is_file():
        text = p.read_text(encoding="utf-8-sig").strip()
    if text.startswith("{"):
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError(f"{label} JSON 必须是对象")
        return data
    out: dict = {}
    parts = re.split(r"[,;]\s*(?=[A-Za-z_α-ωΑ-Ω\u4e00-\u9fff][\w\u4e00-\u9fff]*\s*=)", text)
    for part in parts:
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError(f"{label} 需要 k=v 形式或 JSON 对象：{part!r}")
        key, val = part.split("=", 1)
        key, val = key.strip(), val.strip()
        try:
            parsed = json.loads(val)
        except json.JSONDecodeError:
            try:
                parsed = float(val)
            except ValueError:
                parsed = val
        out[key] = parsed
    return out


def cmd_formula_figure(args) -> int:
    from app.pipelines.formula_figure import (
        FORMULA_FIGURE_VERSION,
        FormulaError,
        export_formula_figure,
    )

    try:
        values = _parse_mapping(getattr(args, "values", ""), label="--values")
        spec = _parse_mapping(getattr(args, "spec", ""), label="--spec")
        result = export_formula_figure(
            getattr(args, "formula", "") or "",
            mechanism=(getattr(args, "mechanism", "") or None),
            values=values,
            spec=spec,
            title=getattr(args, "title", "") or "",
        )
    except (FormulaError, ValueError, json.JSONDecodeError) as exc:
        print(f"公式图解失败：{exc}", file=sys.stderr)
        return 2

    if getattr(args, "out", ""):
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(result["svg"], encoding="utf-8")
        print(f"已写出 {p}")
    if getattr(args, "caption_out", ""):
        p = Path(args.caption_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(result["caption"], encoding="utf-8")
        print(f"已写出 {p}")
    summary = {k: v for k, v in result.items() if k not in ("svg", "example", "caption")}
    summary["example"] = result["example"]
    summary["caption"] = result["caption"]
    if getattr(args, "json_out", ""):
        _emit(summary, args.json_out)
    ex = result["example"]
    print(
        f"公式图解：{result['mechanism']}（{result['mechanism_label']}）；"
        f"示意结果={ex.get('result')}；SVG sha256={result['sha256'][:12]}；"
        f"图元 {result['n_objects']} 个；版本 {FORMULA_FIGURE_VERSION}"
    )
    if getattr(args, "json", False):
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_innovation_scan(args) -> int:
    from app.pipelines.innovation_finder import export_innovation_scan

    if getattr(args, "input", ""):
        text = _read_text(args.input)
    else:
        text = getattr(args, "text", "") or ""
    if not text.strip():
        print("创新点扫描失败：必须提供 --input 文件或 --text 文本", file=sys.stderr)
        return 2

    formulas: list[str] = []
    raw_formulas = getattr(args, "formulas", "") or ""
    if raw_formulas:
        raw = _read_text(raw_formulas) if Path(raw_formulas).exists() else raw_formulas
        stripped = raw.strip()
        if stripped.startswith("["):
            formulas = [str(x) for x in json.loads(stripped)]
        else:
            formulas = [ln.strip() for ln in raw.splitlines()
                        if ln.strip() and not ln.strip().startswith("#")]

    ablations: list[dict] = []
    raw_ablations = getattr(args, "ablations", "") or ""
    if raw_ablations:
        raw = _read_text(raw_ablations) if Path(raw_ablations).exists() else raw_ablations
        data = json.loads(raw)
        if isinstance(data, dict):
            data = data.get("ablations", [])
        if not isinstance(data, list):
            print("创新点扫描失败：--ablations 必须是 JSON 列表或含 ablations 字段的对象", file=sys.stderr)
            return 2
        ablations = data

    evidence: list[str] = []
    if getattr(args, "evidence", ""):
        evidence = [ln.strip() for ln in _read_text(args.evidence).splitlines() if ln.strip()]

    try:
        report = export_innovation_scan(
            text,
            formulas=formulas,
            ablations=ablations,
            evidence_blocks=evidence,
            title=getattr(args, "title", "") or "",
        )
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"创新点扫描失败：{exc}", file=sys.stderr)
        return 2

    markdown = report.get("report_md", "")
    payload = {k: v for k, v in report.items() if k != "report_md"}
    if getattr(args, "report_md", ""):
        p = Path(args.report_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(markdown, encoding="utf-8")
        print(f"已写出 {p}")
    if getattr(args, "out", ""):
        _emit(payload, args.out)

    print(
        f"创新点线索扫描：候选 {report['stats']['candidates']} 条 / 句子 {report['stats']['units']}；"
        f"公式 {report['stats']['formulas']}；消融 {report['stats']['ablations']}；"
        f"注意 {len(report['cautions'])} 条"
    )
    if report.get("decisive"):
        d = report["decisive"]
        print(f"  首选：{d['main_message'][:80]}")
        print(f"  机制：{d['mechanism']}；建议画法：{d['operation']['encoding'][:70]}")
    else:
        print("  未发现达到阈值的候选线索")
    for c in report["candidates"]:
        print(f"  {c['id']} [{c['level']} {c['score']}] {c['sentence'][:70]}")
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1
