"""领域实体：仓储层与管线之间传递的纯数据结构，不依赖 HTTP / ORM。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class ElementType(str, Enum):
    text = "text"
    figure = "figure"
    table = "table"
    formula = "formula"


@dataclass
class Section:
    id: str
    title: str
    level: int = 1
    page: int = 0
    children: list["Section"] = field(default_factory=list)


@dataclass
class Element:
    element_id: str
    paper_id: str
    element_type: ElementType
    section_path: str = ""
    page: int = 0
    order: int = 0
    text: str = ""
    html: str = ""
    latex: str = ""
    image_url: str = ""
    caption: str = ""
    bbox: list[float] = field(default_factory=list)


@dataclass
class Chunk:
    chunk_id: str
    paper_id: str
    text: str
    element_id: str = ""
    parent_chunk_id: str = ""
    role: str = "child"
    indexed: bool = True
    page: int = 0
    section_path: str = ""
    element_type: ElementType = ElementType.text
    image_url: str = ""
    figure_no: str = ""
    table_no: str = ""
    ref_anchors: list[str] = field(default_factory=list)  # 正文里出现的 Fig./Table/Eq. 引用锚点（如 ["fig3","table2"]）
    token_estimate: int = 0


@dataclass
class Hit:
    """一次检索命中。"""
    chunk: Chunk
    score: float = 0.0
    dense_rank: int | None = None
    sparse_rank: int | None = None
    fused_score: float = 0.0
    rerank_score: float = 0.0
    # 轻量 MaxSim 近似分与融合后的最终排序分；rerank_score 保持原值供门控使用
    maxsim_score: float = 0.0
    final_score: float = 0.0


@dataclass
class Paper:
    paper_id: str
    title: str = ""
    authors: str = ""
    year: str = ""
    venue: str = ""
    abstract: str = ""
    outline: list[Section] = field(default_factory=list)
    file_path: str = ""
    content_hash: str = ""
    page_count: int = 0
    status: str = "pending"
    parse_engine: str = ""
    message: str = ""
    n_text: int = 0
    n_figure: int = 0
    n_table: int = 0
    n_formula: int = 0
    n_chunk: int = 0
    created_at: str = ""
    updated_at: str = ""

    @property
    def pdf_path(self) -> Path | None:
        return Path(self.file_path) if self.file_path else None


@dataclass
class ParsedDocument:
    """PDF 解析器的统一输出，MinerU / PyMuPDF 都收敛到这里。"""
    title: str = ""
    authors: str = ""
    year: str = ""
    venue: str = ""
    abstract: str = ""
    page_count: int = 0
    outline: list[Section] = field(default_factory=list)
    elements: list[Element] = field(default_factory=list)
    engine: str = ""
