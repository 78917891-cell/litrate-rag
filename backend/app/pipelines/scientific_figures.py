"""科学数据绘图与图表故事（PaperSpine figures / figure-story 本地化）。

PaperSpine 把科学图当作一等证据：先写清「图要回答什么科学问题、哪一面板是主证据、
每个面板的证据锚点与主张边界」，再生成可编辑矢量源，并校验正文引用与资产哈希。

这里改造为 Literag 的离线纯规则实现，不依赖 matplotlib / cairosvg / 浏览器：
* `build_figure_story` / `validate_figure_story`：图表故事契约与正文引用检查；
* `render_scientific_svg`：从真实数值数据确定性绘制独立可编辑 SVG（bar / line / scatter），
  标注单位、样本量、误差棒（样本标准差）与数据指纹；
* `render_figure_caption`：图注（面板含义、定义、单位、解释边界）。

绝不按文件名或图注臆测图中含义；缺单位、缺证据锚点、缺正文引用都会显性报出。
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any
from xml.sax.saxutils import escape

from app.pipelines.research_analysis import RESEARCH_ANALYSIS_VERSION, _round, _to_number, _unit_of

FIGURE_STORY_VERSION = "figure-story-lex-v1"
SAFE_ID = re.compile(r"^[A-Za-z0-9._-]+$")
REQUIRED_STORY_FIELDS = (
    "figure_role", "scientific_question", "intended_conclusion", "claim_boundary",
    "results_units", "hero_panel", "panels",
)
PANEL_FIELDS = ("panel_id", "question", "role", "evidence_anchor", "intended_reading")
DECISIONS = {"keep", "redesign", "create"}
KINDS = {"bar", "line", "scatter"}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def build_figure_story(
    analysis: dict,
    *,
    figure_id: str,
    label: str,
    scientific_question: str,
    claim: str,
    intended_conclusion: str,
    claim_boundary: str,
    results_units: list[str],
    hero_panel: str,
    figure_role: str = "primary_result",
    decision: str = "create",
    figure_kind: str = "data",
    source_data: str = "",
    panels: list[dict] | None = None,
) -> dict:
    """基于真实分析结果构造图表故事；未给 panels 时按分组自动生成标准面板说明。"""
    if decision not in DECISIONS:
        raise ValueError(f"decision 仅支持 {sorted(DECISIONS)}")
    if figure_kind not in {"data", "conceptual"}:
        raise ValueError("figure_kind 仅支持 data 或 conceptual")

    if panels is None:
        value_col = analysis.get("value_column") or ""
        groups = analysis.get("groups") or []
        unit = _unit_of(value_col) if value_col else "未声明单位"
        panels = [{
            "panel_id": hero_panel,
            "question": scientific_question,
            "role": "primary_result",
            "evidence_anchor": f"data-analysis:{value_col or 'columns'}",
            "intended_reading": f"比较 {len(groups) or '各组'} 个分组在 {value_col or '观测值'}（{unit}）上的分布与差异；"
                                f"样本量与离散度见图注与误差棒。",
        }]
    return {
        "version": FIGURE_STORY_VERSION,
        "analysis_version": analysis.get("version", RESEARCH_ANALYSIS_VERSION),
        "figure_id": figure_id,
        "label": label,
        "caption": f"图 {label} — {claim}",
        "decision": decision,
        "figure_kind": figure_kind,
        "figure_role": figure_role,
        "scientific_question": scientific_question,
        "claim": claim,
        "intended_conclusion": intended_conclusion,
        "claim_boundary": claim_boundary,
        "results_units": list(results_units),
        "hero_panel": hero_panel,
        "panels": panels,
        "source_data": source_data or (f"analysis:{analysis.get('row_count', 0)}rows"),
    }


def validate_figure_story(
    story: dict,
    *,
    manuscript_text: str | None = None,
    asset_sha256: str | None = None,
    declared_asset_sha256: str | None = None,
) -> dict:
    """校验图表故事契约、正文引用与可选资产哈希绑定。"""
    findings: list[str] = []
    if not isinstance(story, dict):
        return {"version": FIGURE_STORY_VERSION, "ok": False, "findings": ["图表故事必须是对象"]}
    fid = _text(story.get("figure_id"))
    if not fid or not SAFE_ID.fullmatch(fid):
        findings.append("figure_id 必须是非空安全标识（字母/数字/._-）")
    for field in ("label", "claim", "caption", *REQUIRED_STORY_FIELDS):
        if _text(story.get(field)) in ("", "[]"):
            findings.append(f"{field} 不能为空")
    if story.get("decision", "create") not in DECISIONS:
        findings.append("decision 必须是 keep / redesign / create 之一")
    units = story.get("results_units")
    if not isinstance(units, list) or not units or any(not _text(u) for u in units):
        findings.append("results_units 必须列出至少一个具名 Results 单元")
    panels = story.get("panels")
    panel_ids: set[str] = set()
    if not isinstance(panels, list) or not panels:
        findings.append("panels 必须是非空列表")
    else:
        for i, panel in enumerate(panels):
            pname = f"panels[{i}]"
            if not isinstance(panel, dict):
                findings.append(f"{pname} 必须是对象")
                continue
            for field in PANEL_FIELDS:
                if not _text(panel.get(field)):
                    findings.append(f"{pname}.{field} 不能为空")
            pid = _text(panel.get("panel_id"))
            if not SAFE_ID.fullmatch(pid) or pid in panel_ids:
                findings.append(f"{pname}.panel_id 必须唯一且安全")
            panel_ids.add(pid)
    if _text(story.get("hero_panel")) not in panel_ids:
        findings.append("hero_panel 必须指向已声明的 panel_id")
    if story.get("figure_kind") == "data" and not _text(story.get("source_data")):
        findings.append("数据图必须声明 source_data 锚点")

    label = _text(story.get("label"))
    if manuscript_text is not None and label:
        body = re.sub(r"(?m)(?<!\\)%.*$", "", manuscript_text)
        if label not in body:
            findings.append(f"正文未引用图标签 {label}（仅有图片或图注不算集成）")
        if not re.search(rf"\\(?:ref|autoref|cref)\{{{re.escape(label)}\}}|\[{re.escape(label)}\]", body):
            findings.append(f"正文缺少 {label} 的交叉引用（\\ref / [{label}]）")

    if declared_asset_sha256 and asset_sha256 and declared_asset_sha256 != asset_sha256:
        findings.append("图表资产哈希与故事契约登记值不一致")

    return {"version": FIGURE_STORY_VERSION, "ok": not findings, "findings": findings}


def _fmt_tick(value: float) -> str:
    if abs(value) >= 1000 or (value != 0 and abs(value) < 0.01):
        return f"{value:.2e}"
    return f"{value:.3g}"


def render_scientific_svg(
    analysis: dict,
    *,
    x_field: str,
    y_field: str,
    err_field: str | None = None,
    kind: str = "bar",
    panel_id: str = "A",
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    width: int = 760,
    height: int = 420,
    claim_boundary: str = "",
) -> dict:
    """从真实数值数据确定性绘制独立可编辑 SVG 科学图。

    `x_field` 可为分组列或有序数值列；`y_field` 必须为数值列；
    `err_field` 可选，为误差半宽列（通常为样本标准差），仅按输入值绘制，不臆造。
    """
    if kind not in KINDS:
        raise ValueError(f"kind 仅支持 {sorted(KINDS)}")
    columns, rows = analysis.get("columns", []), analysis.get("rows", [])
    if x_field not in columns or y_field not in columns:
        raise ValueError(f"字段不存在：x_field={x_field}, y_field={y_field}")

    points: list[dict] = []
    for row in rows:
        y = _to_number(row.get(y_field))
        if y is None:
            continue
        x = row.get(x_field)
        x_val = _to_number(x)
        err = _to_number(row.get(err_field)) if err_field else None
        points.append({
            "x_label": "" if x is None else str(x),
            "x_num": x_val,
            "y": y,
            "err": max(0.0, err) if err is not None else None,
        })
    if not points:
        raise ValueError(f"列 {y_field} 没有可绘制的有效数值")

    unit = _unit_of(y_field)
    data_sha = sha256_text(json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    left, right, top, bottom = 92, 32, 86, 92
    plot_w, plot_h = width - left - right, height - top - bottom
    lows = [p["y"] - (p["err"] or 0.0) for p in points]
    highs = [p["y"] + (p["err"] or 0.0) for p in points]
    y_min, y_max = min(0.0, min(lows)), max(highs)
    if y_max == y_min:
        y_max = y_min + 1.0
    span = y_max - y_min
    y_max = y_max + span * 0.10
    y_min = y_min - (span * 0.04 if y_min < 0 else 0.0)
    span = y_max - y_min

    def y_px(v: float) -> float:
        return top + plot_h - (v - y_min) / span * plot_h

    n = len(points)
    step = plot_w / max(n, 1)
    x_positions = [left + step * (i + 0.5) for i in range(n)]
    for p, px in zip(points, x_positions):
        p["px"] = px

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title or y_field)}">',
        f'<title>{escape(title or f"Panel {panel_id}: {y_field}")}</title>',
        f'<desc>{escape(f"panel={panel_id}; y={y_field}; unit={unit}; n={n}; "
                        f"err={err_field or "none"}; data_sha256={data_sha}; boundary={claim_boundary}")}</desc>',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>',
        f'<rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" fill="none" stroke="#334155" stroke-width="1.2"/>',
    ]
    # 水平网格与刻度
    for i in range(6):
        v = y_min + span * i / 5
        py = y_px(v)
        parts.append(f'<line x1="{left}" y1="{py:.2f}" x2="{left + plot_w}" y2="{py:.2f}" '
                     f'stroke="#e2e8f0" stroke-width="1" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{left - 8}" y="{py + 4:.2f}" text-anchor="end" '
                     f'font-family="sans-serif" font-size="11" fill="#334155">{escape(_fmt_tick(v))}</text>')

    # 标题与轴标签
    parts.append(f'<text x="{left}" y="30" font-family="sans-serif" font-size="15" font-weight="bold" '
                 f'fill="#0f172a">{escape(title or f"Panel {panel_id} · {y_field}")}</text>')
    parts.append(f'<text x="{left + plot_w / 2:.2f}" y="{height - 24}" text-anchor="middle" '
                 f'font-family="sans-serif" font-size="12" fill="#334155">{escape(x_label or x_field)}</text>')
    parts.append(f'<text x="18" y="{top + plot_h / 2:.2f}" text-anchor="middle" '
                 f'transform="rotate(-90 18 {top + plot_h / 2:.2f})" font-family="sans-serif" '
                 f'font-size="12" fill="#334155">{escape(y_label or (f"{y_field} ({unit})" if unit != "未声明单位" else y_field))}</text>')

    if kind == "bar":
        bar_w = min(64.0, step * 0.62)
        for p in points:
            x0, y0 = p["px"] - bar_w / 2, y_px(max(0.0, p["y"]))
            y1 = y_px(min(0.0, p["y"]))
            h = max(1.0, abs(y1 - y0))
            parts.append(f'<rect x="{x0:.2f}" y="{min(y0, y1):.2f}" width="{bar_w:.2f}" height="{h:.2f}" '
                         f'fill="#3b6ea5" stroke="#1e3a5f" stroke-width="0.8" data-label="{escape(p["x_label"])}" '
                         f'data-value="{p["y"]}"><title>{escape(p["x_label"])}: {p["y"]} {escape(unit)}</title></rect>')
    elif kind == "line":
        coords = " ".join(f"{p['px']:.2f},{y_px(p['y']):.2f}" for p in points)
        parts.append(f'<polyline points="{coords}" fill="none" stroke="#3b6ea5" stroke-width="2.2"/>')
        for p in points:
            parts.append(f'<circle cx="{p["px"]:.2f}" cy="{y_px(p["y"]):.2f}" r="4" '
                         f'fill="#3b6ea5" stroke="#ffffff" stroke-width="1.2"><title>'
                         f'{escape(p["x_label"])}: {p["y"]} {escape(unit)}</title></circle>')
    else:  # scatter
        for p in points:
            parts.append(f'<circle cx="{p["px"]:.2f}" cy="{y_px(p["y"]):.2f}" r="4.5" '
                         f'fill="#3b6ea5" stroke="#1e3a5f" stroke-width="0.8"><title>'
                         f'{escape(p["x_label"])}: {p["y"]} {escape(unit)}</title></circle>')

    if err_field:
        for p in points:
            if p["err"] is None:
                continue
            px = p["px"]
            y_hi, y_lo = y_px(p["y"] + p["err"]), y_px(p["y"] - p["err"])
            parts.append(f'<line x1="{px:.2f}" y1="{y_hi:.2f}" x2="{px:.2f}" y2="{y_lo:.2f}" '
                         f'stroke="#0f172a" stroke-width="1.2"/>')
            parts.append(f'<line x1="{px - 4:.2f}" y1="{y_hi:.2f}" x2="{px + 4:.2f}" y2="{y_hi:.2f}" '
                         f'stroke="#0f172a" stroke-width="1.2"/>')
            parts.append(f'<line x1="{px - 4:.2f}" y1="{y_lo:.2f}" x2="{px + 4:.2f}" y2="{y_lo:.2f}" '
                         f'stroke="#0f172a" stroke-width="1.2"/>')

    # x 轴类别标签
    for p in points:
        parts.append(f'<text x="{p["px"]:.2f}" y="{top + plot_h + 18:.2f}" text-anchor="middle" '
                     f'font-family="sans-serif" font-size="11" fill="#334155">{escape(p["x_label"][:18])}</text>')

    err_note = f"误差棒：{err_field}（样本标准差）" if err_field else "误差棒：未展示"
    footer = (f"Panel {panel_id} · n={n} · 单位：{unit} · {err_note} · "
              f"数据指纹：{data_sha[:12]} · 离线确定性绘制")
    parts.append(f'<text x="{left}" y="{height - 6}" font-family="sans-serif" font-size="9" '
                 f'fill="#64748b">{escape(footer)}</text>')
    parts.append("</svg>")
    svg = "\n".join(parts) + "\n"
    return {
        "version": FIGURE_STORY_VERSION,
        "svg": svg,
        "sha256": sha256_text(svg),
        "data_sha256": data_sha,
        "width": width,
        "height": height,
        "kind": kind,
        "panel_id": panel_id,
        "n": n,
        "unit": unit,
        "x_field": x_field,
        "y_field": y_field,
        "err_field": err_field,
        "source_data": f"data_sha256:{data_sha}",
    }


def render_figure_caption(story: dict, figure: dict, analysis: dict | None = None) -> str:
    """输出可直接放进稿件的图注：面板含义、定义、单位、不确定性与解释边界。"""
    unit = figure.get("unit", "未声明单位")
    err = figure.get("err_field")
    lines = [
        f"**图 {story.get('label', 'fig:1')}** — {story.get('claim', '')}",
        "",
        story.get("intended_conclusion", ""),
        "",
    ]
    for panel in story.get("panels", []):
        lines.append(
            f"- 面板 {panel.get('panel_id')}（{panel.get('role', '')}）："
            f"科学问题：{panel.get('question', '')}；证据锚点：`{panel.get('evidence_anchor', '')}`；"
            f"预期读数：{panel.get('intended_reading', '')}"
        )
    lines.extend([
        "",
        f"测量与统计：`{figure.get('y_field', '')}`（单位：{unit}），横轴 `{figure.get('x_field', '')}`；"
        f"独立观测数 n={figure.get('n', 0)}；"
        + (f"误差棒为 `{err}`（样本标准差）。" if err else "未展示误差棒。"),
        f"解释边界：{story.get('claim_boundary', '限于图中数据与展示条件；不得外推。')}",
        f"可编辑矢量源：`figures/{story.get('figure_id', 'figure')}.svg`；"
        f"数据指纹 `{figure.get('data_sha256', '')[:12]}`。",
        "",
    ])
    return "\n".join(lines)
