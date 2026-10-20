"""论文、版面元素、大纲相关的数据契约。"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class ElementType(str, Enum):
    text = "text"
    figure = "figure"
    table = "table"
    formula = "formula"


class PaperStatus(str, Enum):
    pending = "pending"
    parsing = "parsing"
    embedding = "embedding"
    ready = "ready"
    failed = "failed"


class SectionNode(BaseModel):
    id: str
    title: str
    level: int
    page: int
    children: list["SectionNode"] = Field(default_factory=list)


class PaperOut(BaseModel):
    paper_id: str
    title: str
    authors: str = ""
    year: str = ""
    venue: str = ""
    page_count: int = 0
    status: PaperStatus
    parse_engine: str = ""
    message: str = ""
    n_text: int = 0
    n_figure: int = 0
    n_table: int = 0
    n_formula: int = 0
    n_chunk: int = 0
    created_at: str = ""
    updated_at: str = ""


class PaperDetailOut(PaperOut):
    abstract: str = ""
    outline: list[SectionNode] = Field(default_factory=list)


class PaperOutlineOut(BaseModel):
    paper_id: str
    title: str
    outline: list[SectionNode] = Field(default_factory=list)


class ElementOut(BaseModel):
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
    bbox: list[float] = Field(default_factory=list)
    caption: str = ""


class IngestAccepted(BaseModel):
    paper_id: str
    filename: str
    status: PaperStatus
    reused: bool = False  # True = 库里已有同一文件，直接复用未重复解析


class UploadAcceptedOut(BaseModel):
    accepted: list[IngestAccepted] = Field(default_factory=list)
    rejected: list[dict[str, str]] = Field(default_factory=list)
