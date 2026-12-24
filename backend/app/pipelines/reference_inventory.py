"""参考文献清单索引（reference inventory）。

把本地 BibTeX / JSON 文献条目整理成带稳定来源身份的 `REF001` 清单：
- 复用 `support_bank.source_identity` 按 DOI / arXiv / PMID / URL / 归一化标题去重，
  同一篇论文换了 citation key 不会被当成两篇；
- 复用 `ref_verifier.verify_offline` 做 DOI 格式、年份冲突、页码与作者异常检查；
- 输出字段完整度（题名 / 作者 / 年份 / 出处）与重复项，纯离线、零联网。

规则版（`reference-inventory-lex-v1`），与 PaperSpine 的 source_index 形态对齐，
但去重与核验直接复用 Literag 已有纯函数，不另写第二套判定。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.pipelines.ref_verifier import verify_offline
from app.pipelines.support_bank import source_identity

REFERENCE_INVENTORY_VERSION = "reference-inventory-lex-v1"

_ENTRY_START_RE = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.I)
_REQUIRED_FIELDS = ("title", "authors", "year", "venue")
_YEAR_RE = re.compile(r"^(19|20)\d{2}$")


def _strip_braces(value: str) -> str:
    text = (value or "").strip()
    if len(text) >= 2 and text[0] == "{" and text[-1] == "}":
        return text[1:-1].strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1].strip()
    return text.rstrip(",").strip()


def _split_fields(body: str) -> list[str]:
    """按顶层逗号切分 BibTeX 字段，忽略花括号内部与转义逗号。"""
    parts: list[str] = []
    depth = 0
    in_quote = False
    start = 0
    for idx, ch in enumerate(body):
        if ch == "\\":
            continue
        if ch == '"':
            in_quote = not in_quote
            continue
        if in_quote:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts.append(body[start:idx].strip())
            start = idx + 1
    tail = body[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def parse_bibtex(text: str) -> list[dict]:
    """解析 BibTeX 文本为扁平条目字典；容错跳过不完整的条目。"""
    entries: list[dict] = []
    for match in _ENTRY_START_RE.finditer(text or ""):
        open_brace = text.find("{", match.start())
        depth = 0
        end = -1
        for i in range(open_brace, len(text)):
            if text[i] == "{" and (i == 0 or text[i - 1] != "\\"):
                depth += 1
            elif text[i] == "}" and (i == 0 or text[i - 1] != "\\"):
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end == -1:
            continue
        body = text[open_brace + 1:end]
        parts = _split_fields(body)
        if not parts:
            continue
        fields: dict[str, str] = {}
        for part in parts[1:]:
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            name = key.strip().lower()
            if name:
                fields[name] = _strip_braces(value)
        entries.append({
            "key": match.group(2).strip(),
            "kind": match.group(1).strip().lower(),
            "title": fields.get("title", ""),
            "authors": fields.get("author", fields.get("authors", "")),
            "year": fields.get("year", ""),
            "venue": fields.get("journal", fields.get("booktitle", fields.get("venue", ""))),
            "doi": fields.get("doi", ""),
            "pages": fields.get("pages", ""),
            "url": fields.get("url", ""),
            "arxiv": fields.get("arxiv", ""),
        })
    return entries


def _normalize_entry(raw: dict) -> dict:
    return {
        "key": str(raw.get("key") or ""),
        "kind": str(raw.get("kind") or raw.get("type") or "misc"),
        "title": str(raw.get("title") or ""),
        "authors": str(raw.get("authors") or raw.get("author") or ""),
        "year": str(raw.get("year") or ""),
        "venue": str(raw.get("venue") or raw.get("journal") or raw.get("booktitle") or ""),
        "doi": str(raw.get("doi") or ""),
        "pages": str(raw.get("pages") or ""),
        "url": str(raw.get("url") or ""),
        "arxiv": str(raw.get("arxiv") or ""),
    }


@dataclass(frozen=True)
class InventoryItem:
    source_id: str
    kind: str
    title: str
    authors: str
    year: str
    venue: str
    doi: str
    source_identity: str
    missing_fields: tuple[str, ...]
    issues: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "kind": self.kind,
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "venue": self.venue,
            "doi": self.doi,
            "source_identity": self.source_identity,
            "missing_fields": list(self.missing_fields),
            "issues": list(self.issues),
        }


def build_inventory(entries: list[dict]) -> dict:
    """按稳定来源身份去重，生成 REF 清单与离线核验结果。"""
    seen: dict[str, str] = {}
    items: list[InventoryItem] = []
    duplicates: list[dict] = []
    used_keys: set[str] = set()

    for raw in entries:
        item = _normalize_entry(raw)
        anchor = item["doi"] or item["arxiv"] or item["url"] or item["title"] or item["key"]
        identity = source_identity(str(anchor))
        if identity in seen:
            duplicates.append({
                "key": item["key"], "title": item["title"],
                "source_identity": identity, "duplicate_of": seen[identity],
            })
            continue

        missing = tuple(f for f in _REQUIRED_FIELDS if not item[f])
        issues: list[str] = []
        if item["key"] and item["key"] in used_keys:
            issues.append(f"citation key `{item['key']}` 重复")
        if item["year"] and not _YEAR_RE.match(item["year"]):
            issues.append(f"年份格式异常 `{item['year']}`")
        result = verify_offline(
            key=item["key"], title=item["title"], authors=item["authors"],
            year=item["year"], doi=item["doi"], pages=item["pages"],
        )
        issues.extend(f"[{i.severity}] {i.field}: {i.detail}" for i in result.issues)

        source_id = f"REF{len(items) + 1:03d}"
        seen[identity] = source_id
        if item["key"]:
            used_keys.add(item["key"])
        items.append(InventoryItem(
            source_id=source_id,
            kind=item["kind"],
            title=item["title"] or item["key"] or "(无题名)",
            authors=item["authors"],
            year=item["year"],
            venue=item["venue"],
            doi=item["doi"],
            source_identity=identity,
            missing_fields=missing,
            issues=tuple(issues),
        ))

    return {
        "version": REFERENCE_INVENTORY_VERSION,
        "items": [i.to_dict() for i in items],
        "duplicates": duplicates,
        "stats": {
            "input": len(entries),
            "unique": len(items),
            "duplicates": len(duplicates),
            "incomplete": sum(1 for i in items if i.missing_fields),
            "with_issues": sum(1 for i in items if i.issues),
        },
    }


def render_markdown(inventory: dict) -> str:
    stats = inventory.get("stats") or {}
    lines = [
        "# 参考文献清单索引",
        "",
        f"- 版本：`{inventory.get('version', REFERENCE_INVENTORY_VERSION)}`",
        f"- 输入 {stats.get('input', 0)} 条；去重后 {stats.get('unique', 0)} 条；"
        f"重复 {stats.get('duplicates', 0)} 条；字段不全 {stats.get('incomplete', 0)} 条；"
        f"含核验发现 {stats.get('with_issues', 0)} 条",
        "",
        "| Source ID | Type | Title | Year | Venue | DOI | Source Identity | Missing | Issues |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in inventory.get("items") or []:
        cells = [
            str(item.get("source_id") or ""),
            str(item.get("kind") or ""),
            str(item.get("title") or "").replace("|", "\\|"),
            str(item.get("year") or ""),
            str(item.get("venue") or "").replace("|", "\\|"),
            str(item.get("doi") or ""),
            str(item.get("source_identity") or ""),
            ", ".join(item.get("missing_fields") or []),
            "; ".join(item.get("issues") or []).replace("|", "\\|"),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    if inventory.get("duplicates"):
        lines.extend(["", "## 去重记录", ""])
        for dup in inventory["duplicates"]:
            lines.append(
                f"- `{dup['key']}` → {dup['duplicate_of']}（身份 `{dup['source_identity']}`）"
            )
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "REFERENCE_INVENTORY_VERSION", "InventoryItem", "build_inventory",
    "parse_bibtex", "render_markdown",
]
