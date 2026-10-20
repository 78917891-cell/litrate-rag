"""研读项目与批注的数据契约。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class ProjectCreateRequest(BaseModel):
    name: str = Field("", max_length=120)
    description: str = ""
    paper_ids: list[str] = Field(default_factory=list)
    session_ids: list[str] = Field(default_factory=list)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    description: str | None = None
    paper_ids: list[str] | None = None
    session_ids: list[str] | None = None


class ProjectOut(BaseModel):
    project_id: str
    name: str
    description: str
    paper_ids: list[str] = Field(default_factory=list)
    session_ids: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class ProjectDetailOut(ProjectOut):
    annotations: list["AnnotationOut"] = Field(default_factory=list)
    papers: list[dict] = Field(default_factory=list)


class AnnotationCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    paper_id: str = ""
    target_type: str = Field("paper", pattern="^(paper|chunk|figure|table|element)$")
    target_id: str = ""


class AnnotationOut(BaseModel):
    annotation_id: str
    project_id: str
    paper_id: str = ""
    target_type: str = "paper"
    target_id: str = ""
    content: str = ""
    created_at: str = ""


ProjectDetailOut.model_rebuild()
