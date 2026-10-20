"""术语词典契约：中英桥接词表 + 论文级缩写/符号释义。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class TermEntry(BaseModel):
    """一个术语条目。"""

    term: str  # 缩写或符号，如 ViT / mIoU / α
    full: str = ""  # 全称或中文释义，可能为空（仅正文出现过缩写）
    source: str = "definition"  # definition=显式定义, usage=正文使用


class GlossaryOut(BaseModel):
    """全局词典：中文查询词 → 追加的英文检索词。"""

    total: int = 0
    entries: dict[str, str] = Field(default_factory=dict)


class PaperGlossaryOut(BaseModel):
    """单篇论文的术语表：缩写定义 + 符号释义。"""

    paper_id: str
    paper_title: str = ""
    acronyms: list[TermEntry] = Field(default_factory=list)
    symbols: str = ""
    degraded: bool = False
