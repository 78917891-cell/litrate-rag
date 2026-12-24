"""聊天式提交与可编辑论文交付（PaperSpine deliver / interactive-intake 本地化）。

把 PaperSpine 的「聊天里只追问缺失决策 → 从同一份语义源导出可编辑稿件 +
图表/引用/证据附件 + 哈希收据」改造成 Literag 的离线交付管线：

* `WORKFLOW_PRESETS`：四阶段聊天提示词（审阅文献 / 进行分析 / 绘制科学数据 / 提交可编辑论文）；
* `parse_chat_intake`：从聊天文本增量收集必要决策，只追问缺失项，不强制问卷；
* `assemble_manuscript`：组装 Markdown + DOCX + SVG + 图注 + 证据附件 + ZIP + 哈希收据；
  交付前跑稿件守卫与图表故事/正文引用校验，存在 error 时阻断打包。

所有产物都是可编辑的本地文件；不联网、不代投稿、不把编译通过伪装成科学或视觉就绪。
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.pipelines.manuscript_guard import run_guards
from app.pipelines.scientific_figures import validate_figure_story
from app.pipelines.support_bank import verify_support_bank
from app.services.export_service import DOCX_CONTENT_TYPES, DOCX_RELS, _docx_escape, _para

DELIVERY_VERSION = "manuscript-delivery-lex-v1"
INTAKE_CONTRACT = "literag.manuscript-intake"
RECEIPT_CONTRACT = "literag.manuscript-receipt"

WORKFLOW_PRESETS: list[dict] = [
    {
        "id": "literature-review",
        "title": "审阅文献",
        "prompt": "围绕我的研究问题审阅证据：先列每条发现的 [E*] 锚点与原文 snippet，再给来源身份去重结果与跨文献分歧；无出处的意见只作提示。",
        "stage": "study",
    },
    {
        "id": "data-analysis",
        "title": "进行分析",
        "prompt": "对我的真实数据表做描述性统计与分组对比：给出 n、缺失数、均值、样本标准差、极值，并写明成立条件与不确定性，不做推断检验。",
        "stage": "analysis",
    },
    {
        "id": "scientific-figure",
        "title": "绘制科学数据",
        "prompt": "根据分析结果绘制可编辑矢量科学图：先写清科学问题、主面板、证据锚点与主张边界，再输出 SVG 与图注，并校验正文引用。",
        "stage": "figures",
    },
    {
        "id": "manuscript-delivery",
        "title": "提交可编辑论文",
        "prompt": "通过聊天提交可编辑稿件：给出标题、场景、语言与格式，我会只追问缺失的必要决策，然后打包 Markdown/DOCX、SVG 图、证据附件与哈希收据。",
        "stage": "deliver",
    },
]

REQUIRED_INTAKE_FIELDS = ("title", "scene", "output_language")
DEFAULT_INTAKE = {
    "workflow": "build_from_materials",
    "scene": "report",
    "output_language": "zh",
    "formats": ["md", "docx"],
}
SCENES = {"journal", "conference", "competition", "report", "course"}
LANGUAGES = {"zh", "en", "bilingual"}
_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# ------------------------------------------------------------------ 1. 聊天 intake
def parse_chat_intake(message: str, *, current: dict | None = None) -> dict:
    """增量解析聊天消息中的提交决策；只追问缺失的必要字段。

    支持 JSON 对象或自然语言（如「标题：《...》，目标期刊：Nature，语言：中文，格式：docx+md」）。
    已确认的决策合并进 `current`，不会被后续空消息覆盖。
    """
    intake = {**DEFAULT_INTAKE, **(current or {})}
    intake.setdefault("formats", list(DEFAULT_INTAKE["formats"]))
    if isinstance(intake["formats"], str):
        intake["formats"] = [s.strip() for s in re.split(r"[,+/\s]+", intake["formats"]) if s.strip()]
    raw = (message or "").strip()
    if not raw:
        return _intake_result(intake)

    payload: dict | None = None
    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                payload = obj
        except json.JSONDecodeError:
            payload = None
    if payload is not None:
        for key in ("workflow", "scene", "output_language", "title", "author", "target", "scope", "formats"):
            if key in payload and payload[key] not in (None, ""):
                intake[key] = payload[key]
    else:
        low = raw.lower()
        patterns = [
            ("title", r"(?:标题|题目|title)\s*[:：]\s*[《\"]?([^》\"\n，。；,]+)[》\"]?"),
            ("author", r"(?:作者|author)\s*[:：]\s*([^\n，。；,]+)"),
            ("target", r"(?:目标(?:期刊|会议|刊物)?|target(?:\s+venue)?)\s*[:：]\s*([^\n，。；,]+)"),
            ("workflow", r"(?:工作流|workflow)\s*[:：]\s*([a-z_]+)"),
            ("scope", r"(?:范围|边界|不做什么|scope)\s*[:：]\s*([^\n。；]+)"),
        ]
        for key, pattern in patterns:
            m = re.search(pattern, raw, re.IGNORECASE)
            if m:
                intake[key] = m.group(1).strip()
        m = re.search(r"(?:场景|scene|类型)\s*[:：]\s*([a-z_]+)", raw, re.IGNORECASE)
        if m and m.group(1).lower() in SCENES:
            intake["scene"] = m.group(1).lower()
        for zh, code in (("中文", "zh"), ("英文", "en"), ("双语", "bilingual")):
            if zh in raw or re.search(rf"\b{code}\b", low):
                intake["output_language"] = code
                break
        m = re.search(r"(?:格式|formats?)\s*[:：]\s*([a-z0-9+/,_\s]+)", raw, re.IGNORECASE)
        if m:
            fmts = [f.strip().lower() for f in re.split(r"[+/,_\s]+", m.group(1)) if f.strip()]
            valid = [f for f in fmts if f in {"md", "docx", "tex", "svg"}]
            if valid:
                intake["formats"] = list(dict.fromkeys(valid))
        if "bilingual" in low and "output_language" not in intake:
            intake["output_language"] = "bilingual"

    return _intake_result(intake)


def _intake_result(intake: dict) -> dict:
    missing: list[str] = []
    questions: list[str] = []
    if not _text(intake.get("title")):
        missing.append("title")
        questions.append("论文标题是什么？请写「标题：……」")
    if _text(intake.get("scene")) not in SCENES:
        missing.append("scene")
        questions.append("使用场景是哪一类？（journal / conference / competition / report / course）")
    if _text(intake.get("output_language")) not in LANGUAGES:
        missing.append("output_language")
        questions.append("输出语言选哪种？（zh / en / bilingual）")
    return {
        "version": DELIVERY_VERSION,
        "contract": INTAKE_CONTRACT,
        "intake": intake,
        "complete": not missing,
        "missing_fields": missing,
        "questions": questions,
    }


# ------------------------------------------------------------------ 2. DOCX 组装
def markdown_to_docx(title: str, markdown_text: str) -> bytes:
    """把 Markdown 稿件拼成最小可编辑 OOXML .docx（复用现有零依赖打包口径）。"""
    body_parts: list[str] = [_para(title, bold=True, size=32)]
    for line in (markdown_text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        m = _MARKDOWN_HEADING.match(stripped)
        if m:
            size = 30 if len(m.group(1)) <= 2 else 24
            body_parts.append(_para(m.group(2).strip(), bold=True, size=size))
        else:
            body_parts.append(_para(stripped, size=22))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body_parts)}</w:body></w:document>'
    )
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", DOCX_CONTENT_TYPES)
        z.writestr("_rels/.rels", DOCX_RELS)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


# ------------------------------------------------------------------ 3. 可编辑稿件包
def _normalize_sections(sections: Any) -> list[dict]:
    if isinstance(sections, dict):
        return [{"heading": k, "body": str(v)} for k, v in sections.items()]
    if isinstance(sections, list):
        out = []
        for item in sections:
            if isinstance(item, dict):
                out.append({"heading": str(item.get("heading") or item.get("title") or ""),
                            "body": str(item.get("body") or item.get("content") or "")})
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                out.append({"heading": str(item[0]), "body": str(item[1])})
        return out
    return []


def build_receipt(files: dict[str, bytes], *, operation: str, tool_identity: str) -> dict:
    """生成完整输入/输出快照哈希收据；不把打包成功推断为科学或视觉就绪。"""
    return {
        "contract": RECEIPT_CONTRACT,
        "schema_version": "1.0",
        "operation": operation,
        "tool_identity": tool_identity,
        "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "files": [
            {"path": path, "size_bytes": len(data), "sha256": sha256_bytes(data)}
            for path, data in sorted(files.items())
            if path != "receipt.json"
        ],
        "scientific_readiness_inferred": False,
        "visual_readiness_inferred": False,
    }


def assemble_manuscript(
    intake: dict,
    *,
    sections: Any,
    evidence_blocks: list[Any] | None = None,
    support_bank: dict | None = None,
    results_validation: dict | None = None,
    evidence_ledger: dict | None = None,
    literature_review: dict | None = None,
    figure_story: dict | None = None,
    figure_svg: str | None = None,
    figure_caption: str | None = None,
    references: list[str] | None = None,
    output_dir: str | Path | None = None,
    package_name: str = "literag_manuscript",
) -> dict:
    """组装可编辑稿件包；存在 error 级守卫问题时阻断打包。"""
    intake_state = _intake_result(intake)
    if not intake_state["complete"]:
        return {"ok": False, "stage": "intake", "version": DELIVERY_VERSION,
                "missing_fields": intake_state["missing_fields"],
                "findings": intake_state["questions"], "files": {}}

    info = intake_state["intake"]
    title = _text(info["title"])
    normalized = _normalize_sections(sections)
    if not normalized:
        return {"ok": False, "stage": "sections", "version": DELIVERY_VERSION,
                "findings": ["至少需要一节正文内容"], "files": {}}

    evidence_ids = set()
    for item in evidence_blocks or []:
        if isinstance(item, dict):
            ev = str(item.get("evidence_id") or item.get("id") or "")
        else:
            m = re.search(r"\[?E(\d+)\]?", str(item)[:12])
            ev = f"E{m.group(1)}" if m else ""
        if ev:
            evidence_ids.add(ev)

    figure_label = _text((figure_story or {}).get("label"))
    figure_id = _text((figure_story or {}).get("figure_id")) or "figure1"
    figure_sha = sha256_bytes((figure_svg or "").encode("utf-8")) if figure_svg else None

    # 先组装 Markdown，再跑守卫和图表故事/正文引用检查
    lines = [
        f"# {title}",
        "",
        f"> 场景：{info.get('scene')}｜语言：{info.get('output_language')}｜工作流：{info.get('workflow')}"
        + (f"｜目标：{info['target']}" if info.get("target") else ""),
        f"> 作者：{info['author']}" if info.get("author") else "",
        "",
    ]
    for sec in normalized:
        lines.extend([f"## {sec['heading']}" if sec["heading"] else "", sec["body"], ""])
    if figure_svg and figure_label:
        lines.extend([
            f"## 图表（{figure_label}）",
            "",
            f"![{figure_label}](figures/{figure_id}.svg)",
            "",
            figure_caption or _text((figure_story or {}).get("caption")),
            "",
            f"正文中引用见 \\ref{{{figure_label}}} 或 [{figure_label}]。",
            "",
        ])
    if evidence_blocks:
        lines.extend(["## 证据锚点", ""])
        for item in evidence_blocks:
            lines.append(f"- {item if isinstance(item, str) else item.get('text', '')}".strip())
        lines.append("")
    if references:
        lines.extend(["## 参考文献", ""])
        lines.extend(f"- {ref}" for ref in references)
        lines.append("")
    lines.extend([
        "## 交付说明",
        "",
        "- 本稿件由 Literag 离线确定性组装；正文引用、证据锚点与图表资产均保留可编辑源。",
        "- `receipt.json` 记录逐文件 SHA-256；打包成功不代表科学结论或视觉排版的最终通过。",
        "",
    ])
    manuscript_md = "\n".join(line for line in lines if line is not None)

    guard_findings = run_guards(manuscript_md, evidence_refs=evidence_ids or None)
    guard_errors = [f for f in guard_findings if f.severity == "error"]
    guard_warnings = [f for f in guard_findings if f.severity == "warning"]

    story_check = None
    if figure_story:
        story_check = validate_figure_story(
            figure_story,
            manuscript_text=manuscript_md,
            asset_sha256=figure_sha,
            declared_asset_sha256=figure_sha,
        )
    bank_findings = verify_support_bank(support_bank) if support_bank else []
    bank_errors = [f for f in bank_findings if f.severity == "error"]

    blocking: list[str] = [f"[{f.check}] {f.message}" for f in guard_errors]
    if story_check and not story_check["ok"]:
        blocking.extend(story_check["findings"])
    blocking.extend(f"[{f.code}] {f.detail}" for f in bank_errors)
    if blocking:
        return {
            "ok": False, "stage": "guard", "version": DELIVERY_VERSION,
            "findings": blocking,
            "warnings": [f"[{f.check}] {f.message}" for f in guard_warnings],
            "story_check": story_check,
            "files": {},
        }

    files: dict[str, bytes] = {
        "manuscript.md": manuscript_md.encode("utf-8"),
        "manuscript.docx": markdown_to_docx(title, manuscript_md),
        "intake.json": (json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    }
    if figure_svg:
        files[f"figures/{figure_id}.svg"] = figure_svg.encode("utf-8")
    if figure_caption:
        files["captions.md"] = (figure_caption.rstrip() + "\n").encode("utf-8")
    for name, payload in (
        ("literature_review.json", literature_review),
        ("results_validation.json", results_validation),
        ("evidence_ledger.json", evidence_ledger),
        ("figure_story.json", figure_story),
        ("support_bank.json", support_bank),
    ):
        if payload is not None:
            files[name] = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    readme = [
        "# Literag 可编辑稿件包",
        "",
        f"- 标题：{title}",
        f"- 生成时间：{datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')}",
        "- `manuscript.md`：语义主源，可直接编辑",
        "- `manuscript.docx`：可编辑 Word 副本（零外部依赖生成）",
        "- `figures/*.svg`：可编辑矢量科学图与图注",
        "- `*.json`：intake、文献审阅、结果映射、证据台账、图表故事与支持库",
        "- `receipt.json`：逐文件 SHA-256 快照；不改变输入则复用有据可查",
        "",
        "重建方式：修改 `manuscript.md` 或 `figures/*.svg` 后重新运行 `deliver-manuscript`，"
        "无需 Pandoc 或 LaTeX；提交/投稿前仍需人工核查科学结论与排版。",
        "",
    ]
    files["README.md"] = "\n".join(readme).encode("utf-8")
    receipt = build_receipt(files, operation="manuscript-delivery", tool_identity=DELIVERY_VERSION)
    files["receipt.json"] = (json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")

    target_dir = Path(output_dir) if output_dir is not None else Path.cwd() / "delivery"
    target_dir.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        _write_bytes(target_dir / rel, data)

    zip_path = target_dir / f"{package_name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data in sorted(files.items()):
            z.writestr(rel, data)

    return {
        "ok": True,
        "version": DELIVERY_VERSION,
        "output_dir": str(target_dir.resolve()),
        "zip_path": str(zip_path.resolve()),
        "zip_sha256": sha256_bytes(zip_path.read_bytes()),
        "files": [
            {"path": rel, "size_bytes": len(data), "sha256": sha256_bytes(data)}
            for rel, data in sorted(files.items())
        ],
        "warnings": [f"[{f.check}] {f.message}" for f in guard_warnings]
                    + [f"[{f.code}] {f.detail}" for f in bank_findings if f.severity == "warning"],
        "story_check": story_check,
    }
