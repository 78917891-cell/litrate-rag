"""落盘缓存：让重复上传 / 重新入库变成秒级，比赛现场最怕等。

两类缓存：
- ParseCache   ：PDF 解析结果（键 = 文件内容 sha256），含版面切图
- EmbeddingCache：文本 → 向量（键 = 模型名 + 文本 sha256），只补算未命中的部分

两者都只写 data/cache/，删论文不会连带误删（内容寻址，天然按内容复用）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from app.core.logging import get_logger
from app.domain.entities import Element, ElementType, ParsedDocument, Section

logger = get_logger(__name__)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ======================================================================
# PDF 解析缓存
# ======================================================================
class ParseCache:
    def __init__(self, root: Path, enabled: bool = True) -> None:
        self.root = Path(root) / "parse"
        self.enabled = enabled

    def _dir(self, content_hash: str) -> Path:
        return self.root / content_hash[:2] / content_hash

    def path_for(self, content_hash: str) -> Path:
        return self._dir(content_hash) / "parsed.json"

    def image_dir(self, content_hash: str) -> Path:
        return self._dir(content_hash) / "assets"

    def has(self, content_hash: str) -> bool:
        return self.enabled and self.path_for(content_hash).exists()

    def get(self, content_hash: str) -> ParsedDocument | None:
        if not self.has(content_hash):
            return None
        try:
            data = json.loads(self.path_for(content_hash).read_text(encoding="utf-8"))
            return _doc_from_dict(data)
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            logger.warning(
                "parse_cache_invalid",
                extra={"extra_fields": {"hash": content_hash[:8], "err": str(exc)}},
            )
            return None

    def put(self, content_hash: str, doc: ParsedDocument) -> None:
        if not self.enabled:
            return
        try:
            d = self._dir(content_hash)
            (d / "assets").mkdir(parents=True, exist_ok=True)
            self.path_for(content_hash).write_text(
                json.dumps(_doc_to_dict(doc), ensure_ascii=False), encoding="utf-8"
            )
        except OSError as exc:
            logger.warning("parse_cache_write_failed", extra={"extra_fields": {"err": str(exc)}})


# ======================================================================
# Embedding 缓存
# ======================================================================
class EmbeddingCache:
    """文本 → 向量，按模型分文件。只在"整批都未命中"时才写入，避免频繁刷盘。"""

    def __init__(self, root: Path, model: str, dim: int, enabled: bool = True) -> None:
        self.root = Path(root) / "embed"
        self.root.mkdir(parents=True, exist_ok=True)
        self.model = model
        self.dim = dim
        self.enabled = enabled
        self._path = self.root / f"{_safe_name(model)}.jsonl"
        self._map: dict[str, list[float]] | None = None

    def _load(self) -> dict[str, list[float]]:
        if self._map is not None:
            return self._map
        table: dict[str, list[float]] = {}
        if self.enabled and self._path.exists():
            try:
                for line in self._path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if len(rec.get("v", [])) == self.dim:
                        table[rec["k"]] = rec["v"]
            except OSError as exc:
                logger.warning("embed_cache_load_failed", extra={"extra_fields": {"err": str(exc)}})
        self._map = table
        return table

    def lookup(self, texts: list[str]) -> dict[str, list[float]]:
        if not self.enabled or not texts:
            return {}
        table = self._load()
        return {sha256_text(t): table[sha256_text(t)] for t in texts if sha256_text(t) in table}

    def put(self, pairs: Iterable[tuple[str, list[float]]]) -> None:
        if not self.enabled:
            return
        table = self._load()
        lines: list[str] = []
        for text, vec in pairs:
            if len(vec) != self.dim:
                continue
            key = sha256_text(text)
            if key in table:
                continue
            table[key] = vec
            lines.append(json.dumps({"k": key, "v": vec}, ensure_ascii=False))
        if not lines:
            return
        try:
            with self._path.open("a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError as exc:
            logger.warning("embed_cache_write_failed", extra={"extra_fields": {"err": str(exc)}})

    def count(self) -> int:
        return len(self._load())


def _safe_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-._" else "_" for c in name)[:60] or "default"


# ======================================================================
# 序列化
# ======================================================================
def _doc_to_dict(doc: ParsedDocument) -> dict[str, Any]:
    def node(n: Section) -> dict:
        return {
            "id": n.id, "title": n.title, "level": n.level, "page": n.page,
            "children": [node(c) for c in n.children],
        }

    return {
        "engine": doc.engine,
        "title": doc.title,
        "authors": doc.authors,
        "year": doc.year,
        "venue": doc.venue,
        "abstract": doc.abstract,
        "page_count": doc.page_count,
        "outline": [node(n) for n in doc.outline],
        "elements": [_element_to_dict(e) for e in doc.elements],
    }


def _element_to_dict(e: Element) -> dict[str, Any]:
    return {
        "element_id": e.element_id,
        "element_type": e.element_type.value,
        "section_path": e.section_path,
        "page": e.page,
        "order": e.order,
        "text": e.text,
        "html": e.html,
        "latex": e.latex,
        "image": e.image_url.rsplit("/", 1)[-1] if e.image_url else "",
        "caption": e.caption,
        "bbox": e.bbox,
    }


def _doc_from_dict(d: dict) -> ParsedDocument:
    def node(n: dict) -> Section:
        return Section(
            id=n["id"], title=n["title"], level=n["level"], page=n["page"],
            children=[node(c) for c in n.get("children", [])],
        )

    elements = [
        Element(
            element_id=e["element_id"],
            paper_id="",
            element_type=ElementType(e["element_type"]),
            section_path=e["section_path"],
            page=e["page"],
            order=e["order"],
            text=e["text"],
            html=e["html"],
            latex=e["latex"],
            # 只存文件名，调用方按当前 paper_id 重拼完整 URL
            image_url=e.get("image", ""),
            caption=e["caption"],
            bbox=e.get("bbox", []),
        )
        for e in d["elements"]
    ]
    return ParsedDocument(
        engine=d.get("engine", ""),
        title=d.get("title", ""),
        authors=d.get("authors", ""),
        year=d.get("year", ""),
        venue=d.get("venue", ""),
        abstract=d.get("abstract", ""),
        page_count=d.get("page_count", 0),
        outline=[node(n) for n in d.get("outline", [])],
        elements=elements,
    )


def copy_cached_images(src_dir: Path, dst_dir: Path, filenames: Iterable[str]) -> None:
    """把解析缓存里的版面切图复制到当前论文的资产目录。"""
    import shutil

    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in filenames:
        src = src_dir / name
        if src.exists():
            shutil.copyfile(src, dst_dir / name)


__all__ = ["ParseCache", "EmbeddingCache", "sha256_bytes", "sha256_text", "copy_cached_images"]
