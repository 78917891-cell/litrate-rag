"""PDF 版面解析器：把论文拆成 章节 / 正文 / 图 / 表 / 公式 五类元素。

- MinerU：结构化最强，能拿到真正的 LaTeX 与 bbox，需要额外安装 magic-pdf
- PyMuPDF：零额外依赖的降级方案，能拿到图/表/bbox，公式为启发式识别
两者都收敛到统一的 ParsedDocument，上层管线无需关心差异。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path

from app.adapters.paper_meta import extract_paper_meta
from app.core.errors import PaperParseError
from app.core.logging import get_logger
from app.domain.entities import (
    Element,
    ElementType,
    ParsedDocument,
    Section,
)

logger = get_logger(__name__)

FIG_CAPTION_RE = re.compile(r"(figure|fig\.?|图)\s*(\d+[a-z]?)", re.I)
TAB_CAPTION_RE = re.compile(r"(table|tab\.?|表)\s*(\d+[a-z]?)", re.I)
MATH_HINT_RE = re.compile(r"[\u0370-\u03ff\u2200-\u22ff]|\\(sum|prod|int|frac|alpha|beta|theta|hat|bar|mathbb|log|exp|min|max)\b")
SECTION_NAME_RE = re.compile(
    r"^\d*\.?\s*(abstract|introduction|related work|background|method|approach|"
    r"experiments?|results?|discussion|conclusion|references|acknowledg|appendix)\b",
    re.I,
)

# 过小的图片视为装饰性线条/图标，不建图元素
MIN_IMAGE_AREA = 60 * 60


class PdfParser(ABC):
    engine: str = "unknown"

    @abstractmethod
    def parse(self, pdf_path: Path, work_dir: Path, paper_id: str) -> ParsedDocument: ...


# ======================================================================
# PyMuPDF 降级解析器
# ======================================================================
class PyMuPdfParser(PdfParser):
    engine = "pymupdf"

    def __init__(self, asset_dir_factory) -> None:
        self._asset_dir_factory = asset_dir_factory

    def parse(self, pdf_path: Path, work_dir: Path, paper_id: str) -> ParsedDocument:
        fitz = _load_fitz()

        try:
            doc = fitz.open(str(pdf_path))
        except Exception as exc:  # noqa: BLE001 - 打不开就是文件本身有问题
            raise PaperParseError(
                "PDF 无法打开，文件可能已损坏或不是有效的 PDF",
                details={"file": pdf_path.name, "error": str(exc)[:200]},
            ) from exc

        try:
            if doc.needs_pass or doc.is_encrypted:
                raise PaperParseError(
                    "PDF 已加密：请先用阅读器去除密码后再上传",
                    details={"file": pdf_path.name},
                )
            if doc.page_count == 0:
                raise PaperParseError(
                    "PDF 中没有可解析的页面",
                    details={"file": pdf_path.name},
                )
            return self._parse(doc, pdf_path, paper_id)
        finally:
            doc.close()

    # ------------------------------------------------------------------
    def _parse(self, doc, pdf_path: Path, paper_id: str) -> ParsedDocument:
        fitz = _load_fitz()

        asset_dir = self._asset_dir_factory(paper_id)
        elements: list[Element] = []
        outline: list[Section] = []
        section_stack: list[Section] = []
        abstract_parts: list[str] = []
        in_abstract = False
        seq = 0

        # 先扫描全篇，取出现最多的「字号 + 是否加粗」作为正文基准。
        # 注意：嵌入字体下 PyMuPDF 的 bold 标志不可靠（整篇都可能报 True），
        # 所以只有"正文不加粗而这条加粗"时才把加粗当作标题信号。
        styles: Counter = Counter()
        for page in doc:
            for blk in page.get_text("dict").get("blocks", []):
                for line in blk.get("lines", []):
                    for span in line.get("spans", []):
                        if span["text"].strip():
                            styles[(round(span["size"], 1), bool(span["flags"] & 2**4))] += 1
        if styles:
            (body_size, body_bold), _ = styles.most_common(1)[0]
        else:
            body_size, body_bold = 10.0, False

        meta_title = (doc.metadata or {}).get("title", "") or ""

        for page_index, page in enumerate(doc):
            page_no = page_index + 1
            # get_text("dict") 有时会把整页并成一个 block，所以先按「行」重组为段落，
            # 再按段落分类（标题 / 公式 / 正文），避免整页被当成一条证据。
            paras = _paragraphs(page)

            # 1) 表格优先处理，记录其占位区域
            table_zones: list[tuple[float, float, float, float]] = []
            table_captions: dict[int, str] = {}
            try:
                for tab in page.find_tables().tables:
                    rows = tab.extract() or []
                    rows = [[(c or "").strip() for c in row] for row in rows]
                    rows = [r for r in rows if any(r)]
                    if len(rows) < 2:
                        continue
                    rect = fitz.Rect(tab.bbox)
                    table_zones.append(tuple(tab.bbox))
                    cap = self._nearby_caption(paras, tab.bbox, TAB_CAPTION_RE)
                    table_captions[len(table_zones) - 1] = cap
                    seq += 1
                    elements.append(
                        Element(
                            element_id=f"{paper_id}-t{seq}",
                            paper_id=paper_id,
                            element_type=ElementType.table,
                            section_path=self._path_of(section_stack),
                            page=page_no,
                            order=seq,
                            text=_table_to_text(rows, cap),
                            html=_rows_to_html(rows, cap),
                            caption=cap,
                            bbox=list(rect),
                        )
                    )
            except Exception as exc:  # noqa: BLE001 - 表格识别失败不阻塞正文
                logger.debug("table_extract_failed", extra={"extra_fields": {"err": str(exc)}})

            # 2) 图片 → 存 PNG + 抓图注
            for img in page.get_image_info(xrefs=True):
                bbox = img.get("bbox") or (0, 0, 0, 0)
                w = bbox[2] - bbox[0]
                h = bbox[3] - bbox[1]
                if w * h < MIN_IMAGE_AREA:
                    continue
                if self._inside_any(bbox, table_zones):
                    continue
                cap = self._nearby_caption(paras, bbox, FIG_CAPTION_RE)
                m = FIG_CAPTION_RE.search(cap or "")
                figure_no = m.group(2) if m else str(len([e for e in elements if e.element_type == ElementType.figure]) + 1)

                filename = f"fig_p{page_no}_{abs(hash(bbox)) % 100000}.png"
                dest = asset_dir / filename
                try:
                    pix = page.get_pixmap(clip=fitz.Rect(bbox), dpi=160)
                    dest.write_bytes(pix.tobytes("png"))
                except Exception as exc:  # noqa: BLE001
                    logger.debug("figure_render_failed", extra={"extra_fields": {"err": str(exc)}})
                    continue
                seq += 1
                elements.append(
                    Element(
                        element_id=f"{paper_id}-g{seq}",
                        paper_id=paper_id,
                        element_type=ElementType.figure,
                        section_path=self._path_of(section_stack),
                        page=page_no,
                        order=seq,
                        text=cap or f"Figure {figure_no} (page {page_no})",
                        image_url=f"/api/v1/papers/{paper_id}/assets/{filename}",
                        caption=cap,
                        bbox=list(bbox),
                    )
                )

            # 3) 段落：标题进大纲，正文/摘要/公式进元素
            for para in paras:
                if self._inside_any(para["bbox"], table_zones):
                    continue
                text = _clean(para["text"]).strip()
                if len(text) < 2:
                    continue
                size = para["size"] or body_size
                is_bold = bool(para["flags"] & 2 ** 4)
                short = len(text) < 160
                bbox = list(para["bbox"])

                # 图注/表题已经挂在对应图/表元素上，不再重复建正文块
                if FIG_CAPTION_RE.match(text[:20]) or TAB_CAPTION_RE.match(text[:20]):
                    continue

                # 公式优先于标题判定：数学符号密集的行不该被当成章节标题
                if _is_formula(text):
                    seq += 1
                    elements.append(
                        Element(
                            element_id=f"{paper_id}-f{seq}",
                            paper_id=paper_id,
                            element_type=ElementType.formula,
                            section_path=self._path_of(section_stack),
                            page=page_no,
                            order=seq,
                            text=text,
                            latex=text,
                            bbox=bbox,
                        )
                    )
                    continue

                stands_out = is_bold and not body_bold
                is_heading = (
                    short
                    and (size >= body_size * 1.08 or stands_out)
                    and _looks_like_heading(text)
                ) or (short and bool(SECTION_NAME_RE.match(text)))
                if is_heading:
                    level = self._heading_level(text, size, body_size)
                    node = Section(
                        id=f"{paper_id}-s{len(outline) + len(elements)}",
                        title=text,
                        level=level,
                        page=page_no,
                    )
                    self._attach(outline, section_stack, node, level)
                    in_abstract = bool(re.match(r"^\d*\.?\s*abstract", text, re.I))
                    continue

                if in_abstract:
                    abstract_parts.append(text)
                    if re.match(r"^(1\s*\.?\s*introduction)", text, re.I):
                        in_abstract = False
                    continue

                seq += 1
                elements.append(
                    Element(
                        element_id=f"{paper_id}-x{seq}",
                        paper_id=paper_id,
                        element_type=ElementType.text,
                        section_path=self._path_of(section_stack),
                        page=page_no,
                        order=seq,
                        text=text,
                        bbox=bbox,
                    )
                )

        title = meta_title.strip() or self._guess_title(doc)

        # 完全没有文本层 → 大概率是扫描版论文，给出可操作提示而不是"解析出 0 条"
        text_chars = sum(len(e.text) for e in elements)
        if text_chars < 200:
            raise PaperParseError(
                "未检测到文本层，可能是扫描版/图片型 PDF。"
                "请先用 OCR 工具处理，或安装 MinerU（自带 OCR）后重试",
                details={"file": pdf_path.name, "chars": text_chars},
            )

        # 元数据补全：首页文本 → 作者/年份/venue（抽不到就留空，不编造）
        first_page_text = ""
        try:
            first_page_text = doc[0].get_text()
        except Exception:  # noqa: BLE001 - 个别 PDF 首页取文本会抛异常
            pass
        meta = extract_paper_meta(first_page_text, title)
        return ParsedDocument(
            title=title or pdf_path.stem.replace("_", " ")[:120],
            authors=meta["authors"] or self._guess_authors(doc),
            year=meta["year"] or self._guess_year(doc),
            venue=meta["venue"],
            abstract=" ".join(abstract_parts)[:4000],
            page_count=doc.page_count,
            # 标题会被识别成一级标题，从大纲里去掉，避免和论文名重复
            outline=[s for s in outline if s.title != title],
            elements=elements,
            engine=self.engine,
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _inside_any(bbox, zones, pad: float = 2.0) -> bool:
        """判断元素是否落在表格区域内（避免把表内文字当正文）。"""
        x0, y0, x1, y1 = bbox
        for zx0, zy0, zx1, zy1 in zones:
            if x0 >= zx0 - pad and y0 >= zy0 - pad and x1 <= zx1 + pad and y1 <= zy1 + pad:
                return True
        return False

    @staticmethod
    def _nearby_caption(paras, bbox, pattern: re.Pattern) -> str:
        """在图片/表格上下方找 "Figure 3: ..." / "Table 1: ..." 类说明。"""
        bx0, by0, bx1, by1 = bbox
        best: tuple[float, str] | None = None
        for para in paras:
            text = _clean(para["text"]).strip()
            if not text or len(text) > 400:
                continue
            if not pattern.search(text[:40]):
                continue
            ty0, ty1 = para["bbox"][1], para["bbox"][3]
            # 优先图下方，其次图上方
            dist = abs(ty0 - by1) if ty0 >= by1 - 6 else abs(by0 - ty1) * 1.5
            if best is None or dist < best[0]:
                best = (dist, text)
        return best[1] if best else ""

    @staticmethod
    def _path_of(stack: list[Section]) -> str:
        return " > ".join(s.title for s in stack) if stack else ""

    @staticmethod
    def _heading_level(text: str, size: float, body_size: float) -> int:
        m = re.match(r"^(\d+(?:\.\d+)*)\s*[.、)]?\s+", text)
        if m:
            return min(len(m.group(1).split(".")), 4)
        if re.match(r"^(abstract|references|acknowledg|appendix|introduction|conclusion)", text, re.I):
            return 1
        return 1 if size >= body_size * 1.25 else 2

    @staticmethod
    def _attach(outline: list[Section], stack: list[Section], node: Section, level: int) -> None:
        while stack and stack[-1].level >= level:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            outline.append(node)
        stack.append(node)

    @staticmethod
    def _guess_title(doc) -> str:
        """首页字号最大且位置最靠上的短句，通常就是标题。"""
        try:
            paras = _paragraphs(doc[0])
            cands = [p for p in paras if 10 <= len(_clean(p["text"]).strip()) <= 200]
            if not cands:
                return ""
            cands.sort(key=lambda p: (p["bbox"][1], -p["size"]))
            return _clean(cands[0]["text"]).strip()
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _guess_authors(doc) -> str:
        try:
            text = doc[0].get_text()
            for line in text.splitlines()[:12]:
                line = line.strip()
                if "@" in line and len(line) < 300:
                    return re.sub(r"\s+", " ", line)
        except Exception:  # noqa: BLE001
            pass
        return ""

    @staticmethod
    def _guess_year(doc) -> str:
        raw = (doc.metadata or {}).get("creationDate", "") or ""
        m = re.search(r"(20\d{2})", raw)
        return m.group(1) if m else ""


def _clean(text: str) -> str:
    """PDF 里常见的不换行空格/软连字符，统一成普通字符，避免污染检索文本。"""
    return text.replace("\xa0", " ").replace("\xad", "-")


# ======================================================================
# MinerU 解析器（结构化更强，需 magic-pdf）
# ======================================================================
class MinerUParser(PdfParser):
    engine = "mineru"

    def __init__(self, asset_dir_factory, binary: str = "magic-pdf") -> None:
        self._asset_dir_factory = asset_dir_factory
        self._binary = binary

    def parse(self, pdf_path: Path, work_dir: Path, paper_id: str) -> ParsedDocument:
        work_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self._binary, "-p", str(pdf_path), "-o", str(work_dir), "-m", "auto"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)  # noqa: S603
        except subprocess.TimeoutExpired as exc:
            raise PaperParseError(
                "论文解析超时（超过 30 分钟），文件可能过大或扫描版内容过多",
                details={"file": pdf_path.name},
            ) from exc
        except OSError as exc:
            raise PaperParseError(
                "MinerU 无法启动：请确认已安装 magic-pdf 并下载模型，"
                "或将 PDF_PARSER 设为 pymupdf 走轻量解析",
                details={"binary": self._binary, "error": str(exc)[:200]},
            ) from exc
        if proc.returncode != 0:
            raise PaperParseError(
                f"MinerU 解析失败：{proc.stderr[-300:]}",
                details={"file": pdf_path.name},
            )

        content_list = self._find(work_dir, "*_content_list.json")
        if content_list:
            return self._from_content_list(content_list, paper_id)
        markdown = self._find(work_dir, "*.md")
        if markdown:
            return self._from_markdown(markdown, paper_id)
        raise RuntimeError("MinerU 未产出 content_list.json / markdown")

    def _find(self, root: Path, pattern: str) -> Path | None:
        found = sorted(root.rglob(pattern))
        for f in found:
            if f.stat().st_size > 0 and f.name != "layout.pdf":
                return f
        return None

    def _from_content_list(self, path: Path, paper_id: str) -> ParsedDocument:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        base = path.parent
        elements: list[Element] = []
        outline: list[Section] = []
        stack: list[Section] = []
        abstract_parts: list[str] = []
        in_abstract = False
        seq = 0
        title = ""
        head_lines: list[str] = []  # 首页前几条文本，供元数据补全使用

        for item in data:
            kind = (item.get("type") or "").strip()
            page = int(item.get("page_idx", 0)) + 1
            if kind == "text":
                level = int(item.get("text_level") or 0)
                text = (item.get("text") or "").strip()
                if not text:
                    continue
                if page == 1 and len(head_lines) < 12:
                    head_lines.append(text)
                if level and level <= 3:
                    if not title and level == 1:
                        title = text
                    node = Section(id=f"{paper_id}-s{seq}", title=text, level=level, page=page)
                    _attach_flat(outline, stack, node, level)
                    in_abstract = text.lower().startswith("abstract")
                    continue
                if in_abstract:
                    abstract_parts.append(text)
                    continue
                seq += 1
                elements.append(
                    Element(
                        element_id=f"{paper_id}-x{seq}", paper_id=paper_id,
                        element_type=ElementType.text, page=page, order=seq, text=text,
                        section_path=_stack_path(stack), bbox=item.get("bbox") or [],
                    )
                )
            elif kind == "image":
                seq += 1
                img_rel = (item.get("img_path") or "").strip()
                img_src = (base / img_rel) if img_rel else None
                filename = ""
                if img_src and img_src.exists():
                    asset_dir = self._asset_dir_factory(paper_id)
                    filename = f"fig_p{page}_{seq}.png"
                    shutil.copyfile(img_src, asset_dir / filename)
                caps = item.get("image_caption") or []
                cap = " ".join(caps)
                m = FIG_CAPTION_RE.search(cap)
                elements.append(
                    Element(
                        element_id=f"{paper_id}-g{seq}", paper_id=paper_id,
                        element_type=ElementType.figure, page=page, order=seq,
                        text=cap or f"Figure (page {page})",
                        image_url=f"/api/v1/papers/{paper_id}/assets/{filename}" if filename else "",
                        caption=cap, section_path=_stack_path(stack), bbox=item.get("bbox") or [],
                    )
                )
            elif kind == "table":
                seq += 1
                caps = item.get("table_caption") or []
                cap = " ".join(caps)
                html = (item.get("table_body") or "").replace("<table", '<table class="tbl"')
                elements.append(
                    Element(
                        element_id=f"{paper_id}-t{seq}", paper_id=paper_id,
                        element_type=ElementType.table, page=page, order=seq,
                        text=_html_to_text(html) or cap,
                        html=html, caption=cap, section_path=_stack_path(stack),
                        bbox=item.get("bbox") or [],
                    )
                )
            elif kind in ("equation", "interline_equation"):
                seq += 1
                latex = (item.get("latex") or item.get("text") or "").strip()
                elements.append(
                    Element(
                        element_id=f"{paper_id}-f{seq}", paper_id=paper_id,
                        element_type=ElementType.formula, page=page, order=seq,
                        text=latex, latex=item.get("latex") or latex,
                        section_path=_stack_path(stack), bbox=item.get("bbox") or [],
                    )
                )

        meta = extract_paper_meta("\n".join(head_lines), title)
        return ParsedDocument(
            title=title or path.stem.replace("_content_list", ""),
            authors=meta["authors"],
            year=meta["year"],
            venue=meta["venue"],
            abstract=" ".join(abstract_parts)[:4000],
            page_count=max((e.page for e in elements), default=0),
            outline=outline,
            elements=elements,
            engine=self.engine,
        )

    def _from_markdown(self, path: Path, paper_id: str) -> ParsedDocument:
        """content_list.json 缺失时的 Markdown 降级解析。"""
        text = path.read_text(encoding="utf-8")
        base = path.parent
        elements: list[Element] = []
        outline: list[Section] = []
        stack: list[Section] = []
        seq = 0
        lines = text.splitlines()
        title = ""
        abstract_parts: list[str] = []
        in_abstract = False
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            i += 1
            if not line:
                continue

            m_img = re.match(r"!\[(.*?)\]\((images/[^)]+)\)", line)
            if m_img:
                seq += 1
                cap = ""
                if i < len(lines) and FIG_CAPTION_RE.match(lines[i].strip()[:20]):
                    cap = lines[i].strip()
                    i += 1
                src = base / m_img.group(2)
                filename = ""
                if src.exists():
                    asset_dir = self._asset_dir_factory(paper_id)
                    filename = f"fig_md{seq}.png"
                    shutil.copyfile(src, asset_dir / filename)
                elements.append(
                    Element(
                        element_id=f"{paper_id}-g{seq}", paper_id=paper_id,
                        element_type=ElementType.figure, order=seq,
                        text=cap or m_img.group(1), caption=cap,
                        image_url=f"/api/v1/papers/{paper_id}/assets/{filename}" if filename else "",
                        section_path=_stack_path(stack),
                    )
                )
                continue

            m_head = re.match(r"^(#{1,4})\s+(.*)$", line)
            if m_head:
                level = len(m_head.group(1))
                node_title = m_head.group(2).strip()
                if not title and level == 1:
                    title = node_title
                _attach_flat(outline, stack, Section(id=f"{paper_id}-s{seq}", title=node_title, level=level), level)
                in_abstract = node_title.lower().startswith("abstract")
                continue

            m_eq = re.match(r"^\$\$(.+)\$\$$", line)
            if m_eq:
                seq += 1
                elements.append(
                    Element(element_id=f"{paper_id}-f{seq}", paper_id=paper_id,
                            element_type=ElementType.formula, order=seq,
                            text=m_eq.group(1).strip(), latex=m_eq.group(1).strip(),
                            section_path=_stack_path(stack))
                )
                continue

            if line.lstrip().startswith("<table"):
                buf = [line]
                while i < len(lines) and not lines[i].strip().endswith("</table>"):
                    buf.append(lines[i])
                    i += 1
                if i < len(lines):
                    buf.append(lines[i])
                    i += 1
                html = "\n".join(buf)
                seq += 1
                elements.append(
                    Element(element_id=f"{paper_id}-t{seq}", paper_id=paper_id,
                            element_type=ElementType.table, order=seq,
                            html=html, text=_html_to_text(html), section_path=_stack_path(stack))
                )
                continue

            if in_abstract:
                abstract_parts.append(line)
                continue

            seq += 1
            elements.append(
                Element(element_id=f"{paper_id}-x{seq}", paper_id=paper_id,
                        element_type=ElementType.text, order=seq, text=line,
                        section_path=_stack_path(stack))
            )

        meta = extract_paper_meta("\n".join(lines[:30]), title)
        return ParsedDocument(
            title=title or path.stem,
            authors=meta["authors"],
            year=meta["year"],
            venue=meta["venue"],
            abstract=" ".join(abstract_parts)[:4000],
            outline=outline,
            elements=elements,
            engine=self.engine,
        )


# ======================================================================
# 工具函数
# ======================================================================
def _load_fitz():
    """PyMuPDF 兼容导入：新版本推荐 `import pymupdf`，旧版本只有 `fitz`。"""
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover
        import fitz  # type: ignore[no-redef]
    return fitz


def _paragraphs(page) -> list[dict]:
    """把 get_text("dict") 的行重组成段落。

    同一个 PDF 有时候按行返回 block，有时候整页一个 block，
    统一成"字号相同 + 行距接近 → 同一段"的口径，后面分类才稳定。
    """
    rows: list[dict] = []
    for blk in page.get_text("dict").get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            spans = [s for s in line.get("spans", []) if s["text"].strip("\n\xa0 ")]
            if not spans:
                continue
            rows.append(
                {
                    "text": "".join(s["text"] for s in spans),
                    "size": spans[0]["size"],
                    "flags": spans[0]["flags"],
                    "bbox": list(line["bbox"]),
                }
            )

    paras: list[dict] = []
    cur: dict | None = None
    for row in rows:
        if cur is None:
            cur = dict(row)
            continue
        same_size = abs(row["size"] - cur["size"]) < 0.35
        same_style = (row["flags"] & 2 ** 4) == (cur["flags"] & 2 ** 4)
        gap = row["bbox"][1] - cur["bbox"][3]
        if same_size and same_style and -1 < gap < cur["size"] * 1.3:
            cur["text"] = f"{cur['text']} {row['text']}"
            cur["bbox"] = [
                min(cur["bbox"][0], row["bbox"][0]),
                min(cur["bbox"][1], row["bbox"][1]),
                max(cur["bbox"][2], row["bbox"][2]),
                max(cur["bbox"][3], row["bbox"][3]),
            ]
        else:
            paras.append(cur)
            cur = dict(row)
    if cur is not None:
        paras.append(cur)
    return paras


def _first_span(blk: dict) -> dict | None:
    for line in blk.get("lines", []):
        for span in line.get("spans", []):
            if span["text"].strip():
                return span
    return None


def _looks_like_heading(text: str) -> bool:
    if len(text) > 120:
        return False
    if text.endswith(".") and len(text.split()) > 8:
        return False
    return True


def _is_formula(text: str) -> bool:
    compact = text.replace(" ", "")
    if len(compact) < 4 or len(compact) > 400:
        return False
    hits = len(MATH_HINT_RE.findall(text))
    return hits >= 2 and hits / max(len(text.split()), 1) > 0.25


def _rows_to_html(rows: list[list[str]], caption: str = "") -> str:
    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    head, *body = rows
    out = ['<table class="tbl"><thead><tr>']
    out.append("".join(f"<th>{esc(c)}</th>" for c in head))
    out.append("</tr></thead><tbody>")
    for row in body:
        out.append("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>")
    out.append("</tbody></table>")
    if caption:
        out.append(f'<div class="tbl-caption">{esc(caption)}</div>')
    return "".join(out)


def _table_to_text(rows: list[list[str]], caption: str = "") -> str:
    lines = [caption] if caption else []
    for row in rows[:40]:
        cells = [c for c in row if c]
        if cells:
            lines.append(" | ".join(cells))
    return "\n".join(lines)[:4000]


def _html_to_text(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()[:4000]


def _stack_path(stack: list[Section]) -> str:
    return " > ".join(s.title for s in stack)


def _attach_flat(outline: list[Section], stack: list[Section], node: Section, level: int) -> None:
    while stack and stack[-1].level >= level:
        stack.pop()
    if stack:
        stack[-1].children.append(node)
    else:
        outline.append(node)
    stack.append(node)


def build_pdf_parser(settings, asset_dir_factory) -> PdfParser:
    """auto = 优先 MinerU，不可用自动回退 PyMuPDF。"""
    wanted = settings.PDF_PARSER
    if wanted == "mineru":
        return MinerUParser(asset_dir_factory, settings.MINERU_BIN)
    if wanted == "auto":
        if shutil.which(settings.MINERU_BIN):
            return MinerUParser(asset_dir_factory, settings.MINERU_BIN)
        logger.info("mineru_not_found_fallback", extra={"extra_fields": {"fallback": "pymupdf"}})
    return PyMuPdfParser(asset_dir_factory)


__all__ = ["PdfParser", "PyMuPdfParser", "MinerUParser", "build_pdf_parser"]
