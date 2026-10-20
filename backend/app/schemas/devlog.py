"""开发日志 / Prompt 留痕的数据契约（比赛硬性要求：全链路可复现）。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class DevLogRecord(BaseModel):
    id: str
    ts: str
    request_id: str = ""
    kind: str  # ingest / rewrite / embed / rerank / vlm / generate / compare
    provider: str = ""
    model: str = ""
    paper_id: str = ""
    prompt: str = ""
    output: str = ""
    elapsed_ms: int = 0
    degraded: bool = False
    tags: list[str] = Field(default_factory=list)


class DevLogListOut(BaseModel):
    total: int
    items: list[DevLogRecord] = Field(default_factory=list)
