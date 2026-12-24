"""科研审阅与数据分析（PaperSpine study / results-as-validation 本地化）。

把 PaperSpine 的「审阅文献 → 规划分析 → 结果映射 → 证据台账」机制改造成
Literag 的离线纯函数管线：

* 审阅文献：每条发现必须绑定证据锚点 [E*] 与原文 snippet，按稳定来源身份去重；
  无出处的意见只作为 advisory，不升级为结论；冲突显式摆出，不静默融合。
* 进行分析：对真实 CSV / TSV / JSON 表格做确定性描述统计与分组对比，
  输出样本量、缺失数、均值、中位数、样本标准差、极值与变化量；
  不臆造数据、不做推断检验、不把描述性差异当成因果结论。
* Results-as-Validation：校验「结果单元 → 主张 → 证据 → 条件 → 允许/禁止解释」映射。
* 科学证据台账：校验 S/C/N/M/O/R 六类记录、引用前缀、核验状态与边界字段。

所有函数只产出报告，不改写输入；失败或空输入时如实标注，不补造结果。
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import statistics
from typing import Any

from app.pipelines.claim_check import check_claims, verify_claim
from app.pipelines.conflict import detect_conflicts
from app.repositories.bm25_repo import tokenize
from app.pipelines.nature_writing import check_overclaim
from app.pipelines.support_bank import source_identity
from app.schemas.chat import Evidence

RESEARCH_ANALYSIS_VERSION = "research-analysis-lex-v1"

_SENTENCE_RE = re.compile(r"(?<=[.!?。！？])\s+|[\n\r]+")
_ANCHOR_RE = re.compile(r"\[?E(\d+)\]?", re.IGNORECASE)

# Results-as-Validation 表头识别词（按 specificity 从高到低）
CLAIM_TERMS = ("contribution claim", "claim tested", "contribution", "主张", "待验证主张")
EVIDENCE_TERMS = ("result/evidence", "result / evidence", "证据", "结果/证据", "evidence", "result")
UNIT_TERMS = ("results unit", "result unit", "结果单元", "单元")
LOCATOR_TERMS = ("locator", "figure/table", "定位", "证据位置")
CONDITION_TERMS = ("confirmatory condition", "condition", "条件", "适用条件")
ALLOWED_TERMS = ("allowed interpretation", "允许解释", "allowed")
NOT_ALLOWED_TERMS = ("not allowed", "interpretation not", "禁止解释", "不允许")

GROUP_PREFIXES = {
    "sources": "S",
    "claims": "C",
    "numeric_facts": "N",
    "methods": "M",
    "outcomes": "O",
    "results": "R",
}
FINAL_STATES = {"verified", "user_authoritative", "not_applicable"}
PLANNING_STATES = FINAL_STATES | {"planned", "unverified"}
ID_PATTERN = re.compile(r"^[SCNMOR]\d{3,}$")


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _split_sentences(text: str) -> list[str]:
    parts = _SENTENCE_RE.split((text or "").strip())
    return [p.strip() for p in parts if p and len(p.strip()) >= 6]


_BLOCK_SPLIT_RE = re.compile(r"(?m)(?=^\[?E\d{1,2}\]?[\s:])")


def _normalize_blocks(blocks: list[Any]) -> list[str]:
    """兼容 ['[E1] ...']、单个多行证据文件与 [{'id': 'E1', 'text': '...'}] 三种输入。"""
    expanded: list[str] = []
    for item in blocks or []:
        if isinstance(item, dict):
            ev_id = str(item.get("evidence_id") or item.get("id") or "E1").lstrip("[").rstrip("]")
            text = str(item.get("text") or item.get("content") or "")
            expanded.append(f"[{ev_id}] {text}".strip())
        else:
            raw = str(item).strip()
            if not raw:
                continue
            parts = [p.strip() for p in _BLOCK_SPLIT_RE.split(raw) if p.strip()]
            expanded.extend(parts or [raw])
    out: list[str] = []
    for i, raw in enumerate(expanded, start=1):
        hit = _ANCHOR_RE.search(raw[:12])
        out.append(raw if hit else f"[E{i}] {raw}")
    return out


def _token_overlap(tokens: set[str], text: str) -> float:
    if not tokens:
        return 0.0
    body = set(tokenize(text))
    return len(tokens & body) / len(tokens)


def _round(value: float, digits: int = 4) -> float:
    return round(value, digits)


# ------------------------------------------------------------------ 1. 审阅文献
def review_literature(
    question: str,
    evidence_blocks: list[Any],
    *,
    sources: dict[str, str] | None = None,
    title: str = "",
) -> dict:
    """从证据块生成可核查的文献审阅矩阵。

    与 PaperSpine `paper-spine-study` / `evidence-grounded-review` 对齐：
    - 每条发现带 evidence_id、原文 snippet、来源身份与主张边界；
    - 同一文献换标签不抬高唯一来源数；
    - 多篇来源的数值/立场分歧显式列出，不融合成单一结论。
    """
    blocks = _normalize_blocks(evidence_blocks)
    by_id: dict[str, str] = {}
    for i, b in enumerate(blocks, start=1):
        hit = _ANCHOR_RE.search(b)
        by_id[f"E{hit.group(1)}" if hit else f"E{i}"] = b
    source_map = {str(k).lstrip("[").rstrip("]"): v for k, v in (sources or {}).items()}
    question_tokens = set(tokenize(question or ""))

    findings: list[dict] = []
    for ev_id, block in by_id.items():
        body = re.sub(r"^\[?E\d+\]?\s*", "", block)
        ref_text = source_map.get(ev_id) or body.split("\n", 1)[0]
        identity = source_identity(ref_text)
        for sentence in _split_sentences(body):
            verdict = verify_claim(sentence, blocks)
            overclaims = [f.code for f in check_overclaim(sentence)]
            findings.append({
                "finding_id": f"F{len(findings) + 1:03d}",
                "evidence_id": ev_id,
                "snippet": sentence[:400],
                "status": verdict.status,
                "source_ref": ref_text[:240],
                "source_identity": identity,
                "relevance": _round(_token_overlap(question_tokens, sentence)),
                "boundary": "；".join(overclaims) if overclaims else "限于证据原文条件；未检出过度宣称词",
                "numbers": list(verdict.numbers),
                "numbers_ok": verdict.numbers_ok,
            })

    findings.sort(key=lambda row: (-row["relevance"], row["finding_id"]))
    identities = sorted({row["source_identity"] for row in findings})

    conflict_notes: list[dict] = []
    if len(by_id) >= 2:
        evidence_items = [
            Evidence(
                evidence_id=ev_id,
                citation_ref=f"[{ev_id}]",
                paper_id=ev_id,
                paper_title=(source_map.get(ev_id) or block.split("\n", 1)[0])[:160],
                page=1,
                text=re.sub(r"^\[?E\d+\]?\s*", "", block),
            )
            for ev_id, block in by_id.items()
        ]
        for note in detect_conflicts(evidence_items):
            conflict_notes.append({
                "conflict_id": note.conflict_id,
                "kind": note.kind,
                "topic": note.topic,
                "detail": note.detail,
                "evidence_ids": sorted({p.evidence_id for p in note.papers}),
            })

    report = check_claims(question or "", blocks)
    return {
        "version": RESEARCH_ANALYSIS_VERSION,
        "title": title or "文献审阅",
        "question": question or "",
        "evidence_ids": sorted(by_id),
        "findings": findings,
        "conflicts": conflict_notes,
        "sources": {
            "unique_identities": len(identities),
            "identities": identities,
            "duplicated_source_uses": len(findings) - len(identities),
        },
        "stats": {
            "finding_count": len(findings),
            "supported": sum(1 for f in findings if f["status"] == "supported"),
            "partial": sum(1 for f in findings if f["status"] == "partial"),
            "unsupported": sum(1 for f in findings if f["status"] == "unsupported"),
            "question_claim_coverage": report.coverage,
            "conflict_count": len(conflict_notes),
        },
    }


def render_literature_review_md(review: dict) -> str:
    lines = [
        f"# {review.get('title') or '文献审阅'}",
        "",
        f"- 版本：`{review.get('version')}`",
        f"- 研究问题：{review.get('question') or '（未声明）'}",
        f"- 证据块：{', '.join(review.get('evidence_ids', [])) or '无'}",
        f"- 唯一来源：{review.get('sources', {}).get('unique_identities', 0)}；发现 {len(review.get('findings', []))} 条",
        "",
        "## 发现矩阵",
        "",
        "| ID | 锚点 | 状态 | 相关度 | 原文 snippet | 来源身份 | 主张边界 |",
        "| --- | --- | --- | ---: | --- | --- | --- |",
    ]
    for row in review.get("findings", []):
        snippet = row["snippet"].replace("|", "\\|")
        boundary = row["boundary"].replace("|", "\\|")
        lines.append(
            f"| {row['finding_id']} | {row['evidence_id']} | {row['status']} | {row['relevance']} "
            f"| {snippet} | `{row['source_identity']}` | {boundary} |"
        )
    lines.extend(["", "## 显式分歧", ""])
    if review.get("conflicts"):
        for c in review["conflicts"]:
            lines.append(f"- [{c['conflict_id']}][{c['kind']}] {c['topic']}：{c['detail']}（{', '.join(c['evidence_ids'])}）")
    else:
        lines.append("- 未检出跨来源数值/立场冲突（仅代表本地规则覆盖范围）。")
    lines.extend([
        "",
        "## 边界声明",
        "",
        "- 本表只做证据锚定与分歧提示，不合并不同论文的实验条件，不替代人工学术判断。",
        "- 未支撑条目只作 advisory，不得作为论文结论引用。",
        "",
    ])
    return "\n".join(lines)


# ------------------------------------------------------------------ 2. 数据分析
def parse_tabular(text: str) -> dict:
    """解析 CSV / TSV / JSON 表格，只接受真实数值，不补齐缺测值。"""
    raw = (text or "").lstrip("\ufeff").strip()
    if not raw:
        raise ValueError("表格内容为空")

    rows: list[dict[str, Any]] = []
    if raw.startswith(("[", "{")):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 表格解析失败：{exc}") from exc
        if isinstance(payload, list):
            rows = [r for r in payload if isinstance(r, dict)]
        elif isinstance(payload, dict):
            if isinstance(payload.get("rows"), list):
                rows = [r for r in payload["rows"] if isinstance(r, dict)]
            elif isinstance(payload.get("columns"), dict):
                cols = payload["columns"]
                length = max((len(v) for v in cols.values() if isinstance(v, list)), default=0)
                rows = [{k: (v[i] if isinstance(v, list) and i < len(v) else None) for k, v in cols.items()}
                        for i in range(length)]
        if not rows:
            raise ValueError("JSON 表格没有可用的对象行")
        columns = list(dict.fromkeys(k for r in rows for k in r.keys()))
    else:
        first_line = raw.splitlines()[0]
        delimiter = "\t" if "\t" in first_line else ","
        reader = csv.DictReader(io.StringIO(raw), delimiter=delimiter)
        columns = [c.strip() for c in (reader.fieldnames or []) if c and c.strip()]
        if not columns:
            raise ValueError("表格缺少表头")
        for r in reader:
            rows.append({(k.strip() if k else ""): v for k, v in r.items()})

    return {"columns": columns, "rows": rows, "row_count": len(rows)}


def _to_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    token = str(value).strip().replace(",", "")
    if not token or token.lower() in {"na", "n/a", "nan", "null", "-", "none"}:
        return None
    try:
        num = float(token)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _unit_of(column: str, explicit_unit: str = "") -> str:
    if explicit_unit:
        return explicit_unit
    m = re.search(r"[（(]([^()（）]{1,16})[)）]\s*$", column)
    if m:
        return m.group(1).strip()
    m = re.search(r"[_%](ms|s|mm|cm|m|kg|pct|percent|dB|%）)\s*$", column, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return "未声明单位"


def _describe(values: list[float], *, unit: str = "未声明单位", label: str = "") -> dict:
    n = len(values)
    if not n:
        return {"label": label, "n": 0, "missing": 0, "unit": unit, "mean": None,
                "median": None, "stdev": None, "min": None, "max": None}
    return {
        "label": label,
        "n": n,
        "missing": 0,
        "unit": unit,
        "mean": _round(statistics.fmean(values)),
        "median": _round(statistics.median(values)),
        "stdev": _round(statistics.stdev(values)) if n > 1 else 0.0,
        "min": _round(min(values)),
        "max": _round(max(values)),
    }


def analyze_table(
    text: str,
    *,
    group_by: str | None = None,
    value_column: str | None = None,
    unit: str = "",
    baseline: str | None = None,
) -> dict:
    """确定性描述性统计与分组对比；不做推断检验，不臆造缺失值。"""
    table = parse_tabular(text)
    columns, rows = table["columns"], table["rows"]
    column_stats: dict[str, dict] = {}
    for col in columns:
        numbers = [_to_number(r.get(col)) for r in rows]
        valid = [v for v in numbers if v is not None]
        stats = _describe(valid, unit=_unit_of(col, unit), label=col)
        stats["missing"] = len(numbers) - len(valid)
        stats["numeric"] = len(valid) == len(rows) and len(valid) > 0
        column_stats[col] = stats

    groups: list[dict] = []
    comparison: list[dict] = []
    if group_by and value_column:
        if group_by not in columns or value_column not in columns:
            raise ValueError(f"分组列或数值列不存在：group_by={group_by}, value_column={value_column}")
        grouped: dict[str, list[float]] = {}
        missing_by_group: dict[str, int] = {}
        for r in rows:
            key = str(r.get(group_by, "")).strip() or "（空分组）"
            val = _to_number(r.get(value_column))
            grouped.setdefault(key, [])
            missing_by_group.setdefault(key, 0)
            if val is None:
                missing_by_group[key] += 1
            else:
                grouped[key].append(val)
        for key in sorted(grouped):
            desc = _describe(grouped[key], unit=_unit_of(value_column, unit), label=key)
            desc["missing"] = missing_by_group[key]
            groups.append(desc)
        if baseline:
            base_key = baseline
        else:
            baseline_hint = ("baseline", "base", "control", "naive", "基线", "对照", "原始")
            base_key = next(
                (g["label"] for g in groups
                 if any(h in g["label"].lower() for h in baseline_hint)),
                groups[0]["label"] if groups else None,
            )
        base_desc = next((g for g in groups if g["label"] == base_key), None)
        if base_desc and base_desc["mean"] is not None:
            for g in groups:
                if g["label"] == base_key or g["mean"] is None:
                    continue
                delta = _round(g["mean"] - base_desc["mean"])
                rel = _round((g["mean"] - base_desc["mean"]) / abs(base_desc["mean"]) * 100.0) if base_desc["mean"] else None
                comparison.append({
                    "group": g["label"],
                    "baseline": base_key,
                    "delta_mean": delta,
                    "relative_change_pct": rel,
                    "unit": g["unit"],
                })

    numeric_columns = [c for c, s in column_stats.items() if s["numeric"]]
    return {
        "version": RESEARCH_ANALYSIS_VERSION,
        "row_count": len(rows),
        "columns": columns,
        "rows": rows,
        "numeric_columns": numeric_columns,
        "column_stats": column_stats,
        "group_by": group_by,
        "value_column": value_column,
        "baseline": baseline or (groups[0]["label"] if groups else None),
        "groups": groups,
        "comparison": comparison,
        "conditions": "离线描述性统计；仅使用输入表格中真实存在的数值，缺测值被排除并计数。",
        "uncertainty": "样本标准差与极值范围反映离散度；未做置信区间、显著性检验或因果归因。",
    }


def render_analysis_md(analysis: dict) -> str:
    lines = [
        "# 数据分析报告",
        "",
        f"- 版本：`{analysis['version']}`",
        f"- 样本行数：{analysis['row_count']}；数值列：{', '.join(analysis['numeric_columns']) or '无'}",
        "",
        "| 列 | n | 缺失 | 均值 | 中位数 | 样本标准差 | 最小 | 最大 | 单位 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for col in analysis["columns"]:
        s = analysis["column_stats"][col]
        fmt = lambda v: "—" if v is None else str(v)
        lines.append(
            f"| {col} | {s['n']} | {s['missing']} | {fmt(s['mean'])} | {fmt(s['median'])} "
            f"| {fmt(s['stdev'])} | {fmt(s['min'])} | {fmt(s['max'])} | {s['unit']} |"
        )
    if analysis.get("groups"):
        lines.extend(["", "## 分组对比", "", "| 分组 | n | 均值 | 样本标准差 | 单位 | 相对基线变化 |", "| --- | ---: | ---: | ---: | --- | --- |"])
        comp = {c["group"]: c for c in analysis["comparison"]}
        for g in analysis["groups"]:
            c = comp.get(g["label"])
            delta = f"{c['delta_mean']:+g}（{c['relative_change_pct']:+.2f}%）" if c else "基线"
            lines.append(f"| {g['label']} | {g['n']} | {g['mean']} | {g['stdev']} | {g['unit']} | {delta} |")
    lines.extend([
        "",
        "## 解释边界",
        "",
        f"- 条件：{analysis['conditions']}",
        f"- 不确定性：{analysis['uncertainty']}",
        "",
    ])
    return "\n".join(lines)


# ------------------------------------------------------------------ 3. Results-as-Validation
def _markdown_table(text: str) -> tuple[list[str], list[list[str]]]:
    lines = [ln.strip() for ln in (text or "").splitlines()]
    header: list[str] = []
    rows: list[list[str]] = []
    in_table = False
    for line in lines:
        if not line.startswith("|"):
            if in_table:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", c or "") for c in cells):
            in_table = True
            continue
        if not header:
            header = cells
            in_table = True
        elif in_table:
            rows.append(cells)
    return header, rows


def _find_column(header: list[str], terms: tuple[str, ...]) -> int:
    lowered = [c.lower() for c in header]
    for term in terms:
        for idx, cell in enumerate(lowered):
            if term in cell:
                return idx
    return -1


def _cell(row: list[str], idx: int) -> str:
    return row[idx].strip() if 0 <= idx < len(row) else ""


def validate_results_table(markdown_text: str) -> dict:
    """校验 Results-as-Validation 映射表：硬错误与警告分开。"""
    findings: list[str] = []
    warnings: list[str] = []
    header, rows = _markdown_table(markdown_text)
    if not header:
        return {"version": RESEARCH_ANALYSIS_VERSION, "ok": False, "row_count": 0,
                "mapped_rows": 0, "findings": ["缺少 Markdown 结果映射表"], "warnings": []}
    claim_idx = _find_column(header, CLAIM_TERMS)
    evidence_idx = _find_column(header, EVIDENCE_TERMS)
    unit_idx = _find_column(header, UNIT_TERMS)
    locator_idx = _find_column(header, LOCATOR_TERMS)
    condition_idx = _find_column(header, CONDITION_TERMS)
    allowed_idx = _find_column(header, ALLOWED_TERMS)
    not_allowed_idx = _find_column(header, NOT_ALLOWED_TERMS)

    if claim_idx < 0:
        findings.append("缺少「Contribution Claim Tested / 待验证主张」列")
    if evidence_idx < 0:
        findings.append("缺少「Result/Evidence / 结果/证据」列")
    data_rows = [r for r in rows if any(c.strip() for c in r)]
    if not data_rows:
        findings.append("结果映射表没有数据行")

    mapped = 0
    for i, row in enumerate(data_rows, start=1):
        label = _cell(row, unit_idx) or f"第 {i} 行"
        claim, evidence = _cell(row, claim_idx), _cell(row, evidence_idx)
        if not claim:
            findings.append(f"{label}：只有指标/结果、没有对应的主张映射（metric-only row）")
        if not evidence:
            findings.append(f"{label}：主张没有对应结果/证据")
        if claim and evidence:
            mapped += 1
        for idx, name in ((locator_idx, "证据定位"), (condition_idx, "确认条件")):
            if idx >= 0 and not _cell(row, idx):
                warnings.append(f"{label}：{name}为空，读者无法核查成立范围")
        if allowed_idx >= 0 and not _cell(row, allowed_idx):
            warnings.append(f"{label}：允许解释为空，需写明证据支持的最强诚实解读")
        if not_allowed_idx >= 0 and not _cell(row, not_allowed_idx):
            warnings.append(f"{label}：禁止解释为空，最容易导致过度宣称")

    return {
        "version": RESEARCH_ANALYSIS_VERSION,
        "ok": not findings,
        "row_count": len(data_rows),
        "mapped_rows": mapped,
        "findings": findings,
        "warnings": warnings,
    }


# ------------------------------------------------------------------ 4. 科学证据台账
def _refs(record: dict, key: str) -> list[str]:
    value = record.get(key, [])
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item)]
    return []


def validate_evidence_ledger(ledger: dict, *, phase: str = "planning") -> dict:
    """校验 S/C/N/M/O/R 科学证据台账；planning 与 final 两档口径。"""
    if phase not in {"planning", "final"}:
        raise ValueError("phase 仅支持 planning 或 final")
    findings: list[str] = []
    if not isinstance(ledger, dict):
        return {"version": RESEARCH_ANALYSIS_VERSION, "phase": phase, "ok": False,
                "counts": {}, "linked_records": 0, "verified_records": 0,
                "findings": ["台账根节点必须是 JSON 对象"]}
    records_root = ledger.get("records", {})
    grouped: dict[str, list[dict]] = {}
    for group in GROUP_PREFIXES:
        value = records_root.get(group, []) if isinstance(records_root, dict) else []
        grouped[group] = [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
    counts = {g: len(v) for g, v in grouped.items()}
    for required in ("sources", "claims", "methods", "outcomes", "results"):
        if not grouped[required]:
            findings.append(f"records.{required} 至少需包含一条记录")

    all_ids: dict[str, str] = {}
    for group, records in grouped.items():
        prefix = GROUP_PREFIXES[group]
        for idx, rec in enumerate(records, start=1):
            rid = _text(rec.get("id"))
            if not ID_PATTERN.fullmatch(rid) or not rid.startswith(prefix):
                findings.append(f"records.{group}[{idx}] 的 id '{rid}' 不合法，应为 {prefix}### 形式")
                continue
            if rid in all_ids:
                findings.append(f"重复记录 id：{rid}")
            all_ids[rid] = group

    allowed_states = PLANNING_STATES if phase == "planning" else FINAL_STATES
    linked = verified = 0
    for group, records in grouped.items():
        for rec in records:
            rid = _text(rec.get("id")) or f"{group} 记录"
            state = _text(rec.get("verification_state")).lower()
            if state:
                if state not in allowed_states:
                    findings.append(f"{rid} 的 verification_state '{state}' 在 {phase} 阶段不允许")
                if state in FINAL_STATES:
                    verified += 1
                if state == "verified" and not _text(rec.get("verified_by")):
                    findings.append(f"{rid} 标记为 verified 但缺少 verified_by")
                if state == "user_authoritative" and not _text(rec.get("evidence_locator")):
                    findings.append(f"{rid} 标记为 user_authoritative 但缺少 evidence_locator")
            elif group in {"sources", "numeric_facts", "methods", "results"}:
                findings.append(f"{rid} 必须声明 verification_state")

            for key, expected in (
                ("source_ids", "S"), ("claim_ids", "C"), ("numeric_fact_ids", "N"),
                ("method_ids", "M"), ("outcome_ids", "O"), ("result_ids", "R"),
            ):
                for ref in _refs(rec, key):
                    if ref not in all_ids:
                        findings.append(f"{rid}.{key} 引用了不存在的 id {ref}")
                    elif not ref.startswith(expected):
                        findings.append(f"{rid}.{key} 引用 {ref}，应为 {expected}### 形式")
                    else:
                        linked += 1

    for claim in grouped["claims"]:
        rid = _text(claim.get("id"))
        if not _text(claim.get("text")):
            findings.append(f"{rid} 缺少主张文本")
        if not _text(claim.get("boundary")):
            findings.append(f"{rid} 缺少主张边界 boundary")
        if not _refs(claim, "source_ids") and not _refs(claim, "result_ids"):
            findings.append(f"{rid} 必须链接 source_ids 或 result_ids")

    for result in grouped["results"]:
        rid = _text(result.get("id"))
        if not _refs(result, "claim_ids"):
            findings.append(f"{rid} 必须链接至少一个 claim_id")
        if not _refs(result, "method_ids") or not _refs(result, "outcome_ids"):
            findings.append(f"{rid} 必须链接 method_ids 与 outcome_ids")
        if not _text(result.get("conditions")):
            findings.append(f"{rid} 缺少成立条件 conditions")
        if not _text(result.get("uncertainty")):
            findings.append(f"{rid} 缺少不确定性/统计边界说明 uncertainty")

    if phase == "final":
        for claim in grouped["claims"]:
            if claim.get("used_in_final") is True and not _refs(claim, "result_ids"):
                findings.append(f"{_text(claim.get('id'))} 用于终稿但没有 result_ids")
        if _text(ledger.get("status")).lower() != "manuscript_ready":
            findings.append("final 阶段台账 status 必须为 manuscript_ready")

    return {
        "version": RESEARCH_ANALYSIS_VERSION,
        "phase": phase,
        "ok": not findings,
        "counts": counts,
        "linked_records": linked,
        "verified_records": verified,
        "findings": findings,
    }


def render_ledger_check_md(result: dict) -> str:
    lines = [
        "# 科学证据台账校验",
        "",
        f"- 版本：`{result['version']}`；阶段：`{result['phase']}`；判定：{'PASS' if result['ok'] else 'FAIL'}",
        f"- 有效链接：{result['linked_records']}；终态核验记录：{result['verified_records']}",
        "",
        "## 记录计数",
        "",
    ]
    lines.extend(f"- {k}: {v}" for k, v in result.get("counts", {}).items())
    lines.extend(["", "## 问题", ""])
    lines.extend(f"- {item}" for item in result["findings"]) if result["findings"] else lines.append("- 无")
    lines.append("")
    return "\n".join(lines)
