"""导出功能的数据契约：BibTeX、Word。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class DocxMessageIn(BaseModel):
    role: str
    content: str = ""


class DocxExportRequest(BaseModel):
    title: str = "Literag 研读笔记"
    messages: list[DocxMessageIn] = Field(default_factory=list)
