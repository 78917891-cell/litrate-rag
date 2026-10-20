"""对话、检索证据、引用溯源、论文对比的数据契约。"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class ChatRole(str, Enum):
    user = "user"
    assistant = "assistant"


class HistoryItem(BaseModel):
    role: ChatRole
    content: str = ""


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    paper_ids: list[str] = Field(default_factory=list)
    session_id: str = ""
    history: list[HistoryItem] = Field(default_factory=list)
    preset: str = ""  # 研读预设模板 id（来自 /chat/presets），影响答案结构与检索聚焦


class Citation(BaseModel):
    """引用溯源：论文 + 页码 + 图/表编号。"""
    ref: str  # [1]
    paper_id: str
    paper_title: str = ""
    page: int = 0
    section: str = ""
    element_type: str = "text"
    figure_no: str = ""
    table_no: str = ""
    element_id: str = ""
    snippet: str = ""
    image_url: str = ""


class Evidence(BaseModel):
    evidence_id: str  # E1
    citation_ref: str
    paper_id: str
    paper_title: str = ""
    element_type: str = "text"
    page: int = 0
    section: str = ""
    figure_no: str = ""
    text: str = ""
    html: str = ""
    latex: str = ""
    image_url: str = ""
    score: float = 0.0
    vlm_note: str = ""


class StageInfo(BaseModel):
    name: str
    elapsed_ms: int = 0
    detail: str = ""


# ------------------------------------------------------------------ 检索轨迹（可解释性）
class TraceCandidate(BaseModel):
    """一个候选块在检索链路里的完整履历：从哪路召回、融合分、精排分、是否入选。"""

    chunk_id: str
    paper_id: str
    paper_title: str = ""
    page: int = 0
    element_type: str = "text"
    figure_no: str = ""
    evidence_id: str = ""  # 入选后才对应 E1..En
    dense_rank: int | None = None
    sparse_rank: int | None = None
    fused_score: float = 0.0
    rerank_score: float = 0.0
    selected: bool = False
    preview: str = ""


class RetrievalTrace(BaseModel):
    """把"系统到底做了什么"摊开：原始问题 → 改写 → 双语扩展 → 子查询 → 候选 → 精排 → 选中。"""

    original_query: str = ""
    rewritten_query: str = ""
    expanded_query: str = ""
    expand_terms: list[str] = Field(default_factory=list)
    sub_queries: list[str] = Field(default_factory=list)
    intent: str = "simple"
    top_k: int = 0
    evidence_budget: int = 0
    evidence_tokens: int = 0
    candidates: list[TraceCandidate] = Field(default_factory=list)


class ChatResponse(BaseModel):
    session_id: str
    question: str
    answer: str
    rewritten_query: str = ""
    citations: list[Citation] = Field(default_factory=list)
    evidences: list[Evidence] = Field(default_factory=list)
    stages: list[StageInfo] = Field(default_factory=list)
    trace: RetrievalTrace | None = None
    conflicts: list[dict] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str = ""
    elapsed_ms: int = 0


class CompareAspect(BaseModel):
    aspect: str
    value: str = ""


class PaperCard(BaseModel):
    paper_id: str
    title: str
    authors: str = ""
    year: str = ""
    venue: str = ""
    innovation: str = ""
    method: str = ""
    dataset: str = ""
    metrics: str = ""
    limitations: str = ""
    contributions: list[str] = Field(default_factory=list)


class CompareRequest(BaseModel):
    paper_ids: list[str] = Field(..., min_length=1, max_length=8)


class CompareResponse(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, str]] = Field(default_factory=list)
    cards: list[PaperCard] = Field(default_factory=list)
    summary: str = ""
    degraded: bool = False


# ------------------------------------------------------------------ 用户反馈闭环
class FeedbackIn(BaseModel):
    """一次问答的用户打分：👍 / 👎 + 备注，用于 bad case 归因。"""

    session_id: str = ""
    message_id: str = ""
    question: str = ""
    answer: str = ""
    rating: str = Field(..., pattern="^(up|down)$")
    comment: str = ""
    paper_ids: list[str] = Field(default_factory=list)


class FeedbackOut(BaseModel):
    feedback_id: str
    rating: str
    created_at: str


class FeedbackStatsOut(BaseModel):
    total: int = 0
    up: int = 0
    down: int = 0
    up_rate: float = 0.0


# ------------------------------------------------------------------ 会话持久化
class SessionCreateRequest(BaseModel):
    paper_ids: list[str] = Field(default_factory=list)
    title: str = ""


class SessionOut(BaseModel):
    session_id: str
    title: str = ""
    paper_ids: list[str] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    message_count: int = 0


class MessageOut(BaseModel):
    message_id: str
    session_id: str
    role: str
    content: str = ""
    citations: list[dict] = Field(default_factory=list)
    evidences: list[dict] = Field(default_factory=list)
    created_at: str = ""


class SessionDetailOut(SessionOut):
    messages: list[MessageOut] = Field(default_factory=list)
