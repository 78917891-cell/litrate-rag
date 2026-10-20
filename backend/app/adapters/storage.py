"""本地存储适配器：论文 PDF、版面切图、页面预览图。"""
from __future__ import annotations

import io
import re
from pathlib import Path

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _load_fitz():
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover
        import fitz  # type: ignore[no-redef]
    return fitz


class LocalStorage:
    def __init__(self, upload_dir: Path, asset_dir: Path, parse_dir: Path) -> None:
        self.upload_dir = Path(upload_dir)
        self.asset_dir = Path(asset_dir)
        self.parse_dir = Path(parse_dir)
        for p in (self.upload_dir, self.asset_dir, self.parse_dir):
            p.mkdir(parents=True, exist_ok=True)

    def paper_dir(self, paper_id: str) -> Path:
        d = self.upload_dir / paper_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def asset_dir_for(self, paper_id: str) -> Path:
        d = self.asset_dir / paper_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def parse_dir_for(self, paper_id: str) -> Path:
        d = self.parse_dir / paper_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_upload(self, paper_id: str, filename: str, data: bytes) -> Path:
        safe = _SAFE_RE.sub("_", filename)[-120:] or "paper.pdf"
        dest = self.paper_dir(paper_id) / safe
        dest.write_bytes(data)
        return dest

    def remove_paper_files(self, paper_id: str) -> None:
        import shutil

        for d in (self.upload_dir / paper_id, self.asset_dir / paper_id, self.parse_dir / paper_id):
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)

    # ---------------------------------------------------------------- 预览图
    def render_page_png(self, pdf_path: Path, page_no: int, dpi: int = 110) -> bytes:
        fitz = _load_fitz()

        with fitz.open(str(pdf_path)) as doc:
            total = doc.page_count
            if page_no < 1 or page_no > total:
                raise IndexError(f"页码越界：{page_no} / {total}")
            pix = doc[page_no - 1].get_pixmap(dpi=dpi)
            buf = io.BytesIO(pix.tobytes("png"))
            return buf.getvalue()

    def render_bbox_png(self, pdf_path: Path, page_no: int, bbox: list[float], dpi: int = 160) -> bytes:
        fitz = _load_fitz()

        with fitz.open(str(pdf_path)) as doc:
            rect = fitz.Rect(*bbox)
            pix = doc[page_no - 1].get_pixmap(clip=rect, dpi=dpi)
            return io.BytesIO(pix.tobytes("png")).getvalue()


__all__ = ["LocalStorage"]
