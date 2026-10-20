"""Prompt 版本契约：把提示词的演进过程变成可查询、可回放的数据。

比赛硬性要求之一是"Prompt 演进日志"。与其让日志只躺在 Markdown 里，
这里把它做成结构化 API，前端可以直接对比版本间的差异——
评测发现 bad case → 改 prompt → 复跑评测 → 版本留痕，形成闭环。
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class PromptVersionOut(BaseModel):
    """单个 Prompt 版本的完整档案。"""

    version: str
    status: str = "archived"  # current / archived
    summary: str = ""  # 这个版本想解决什么
    problem: str = ""  # 上一个版本暴露出的具体问题（bad case 驱动）
    changes: list[str] = Field(default_factory=list)  # 相对上一版的改动点
    snippet: str = ""  # 代表性片段，方便答辩时直接展示


class PromptVersionListOut(BaseModel):
    current: str = ""  # 当前生效版本（与 pipelines.prompts.PROMPT_VERSION 对齐）
    items: list[PromptVersionOut] = Field(default_factory=list)
