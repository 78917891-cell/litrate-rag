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
    # 来源标记：结论是看图得出（figure_image）还是只用了图注文字（figure_caption）
    source_kind: str = ""
    used_images: bool = False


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
    # 来源标记（source-tag-v1）：text / figure_image / figure_caption / table / formula。
    # used_images 与 paper-qa 同名，表示这条证据的结论真的用到了图，而不只是图注文字。
    source_kind: str = ""
    used_images: bool = False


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
    maxsim_score: float = 0.0  # 轻量 MaxSim 近似分（非 ColBERT）
    final_score: float = 0.0  # 融合后排序分
    selected: bool = False
    below_gate: bool = False  # 精排分低于置信门控阈值，被噪声过滤丢弃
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
    noise_filtered: int = 0  # 被置信门控丢弃的噪声候选数量
    gate_threshold: float = 0.0  # 置信门控阈值（最高分 × 门控比）
    adaptive_recall: bool = False  # 是否触发低置信补召回
    adaptive_reason: str = ""  # 补召回触发原因
    adaptive_gain: int = 0  # 补召回后有效证据净增
    feedback_terms: list[str] = Field(default_factory=list)  # 由差评反馈复用的检索词
    retrieval_mode: str = "thinking"  # QUICK / THINKING 检索档位（OpenViking 思路）
    l0_route: dict = Field(default_factory=dict)  # L0 摘要前置路由结果
    profile: dict = Field(default_factory=dict)  # 生效的命名配置预设（high_quality/fast/debug）
    config_fingerprint: dict = Field(default_factory=dict)  # 生效检索参数的稳定指纹（口径可比性判据）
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
    refused: bool = False  # 证据分级后无可用证据：确定性拒答，未调用生成模型
    refusal_reason: str = ""
    grading: dict = Field(default_factory=dict)  # 逐条证据分级结果
    rcs: dict = Field(default_factory=dict)  # RCS 语境化摘要：逐块打分、cutoff 筛选、最终来源数
    source_tags: dict = Field(default_factory=dict)  # 证据来源标记统计（看图 / 图注 / 正文）
    profile: dict = Field(default_factory=dict)  # 本次回答生效的配置预设及参数
    config_fingerprint: dict = Field(default_factory=dict)  # 本次回答的检索配置指纹
    evidence_capsule: dict = Field(default_factory=dict)  # 证据胶囊摘要（完整胶囊落盘可校验）
    citation_check: dict = Field(default_factory=dict)  # 引用逐字校验结果
    faithfulness: dict = Field(default_factory=dict)  # 生成后忠实度自检（Self-RAG）
    reflexion: dict = Field(default_factory=dict)  # 答案层反思结果
    claims: dict = Field(default_factory=dict)  # 逐句主张核查（Trustworthy RAG）
    answer_fields: dict = Field(default_factory=dict)  # 结构化答案字段（Typed RAG）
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
    backbone: str = ""
    params: str = ""
    flops: str = ""
    resolution: str = ""
    train_strategy: str = ""


# 统一对比维度（自动识别，顺序即表格行序）；研究生写综述可直接复用
COMPARE_DIMENSIONS = [
    "核心创新点", "方法要点", "骨干网络", "输入分辨率", "参数量", "FLOPs",
    "数据集", "主要指标", "训练策略", "局限性",
]


class CompareRequest(BaseModel):
    paper_ids: list[str] = Field(..., min_length=1, max_length=8)


class CompareResponse(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, str]] = Field(default_factory=list)
    # 每个单元格的来源标记：original=论文原文直接给出 / inferred=模型推算 / regex=正则抽取
    row_sources: dict[str, dict[str, str]] = Field(default_factory=dict)
    metric_notes: list[str] = Field(default_factory=list)
    cards: list[PaperCard] = Field(default_factory=list)
    summary: str = ""
    degraded: bool = False


# ------------------------------------------------------------------ 用户反馈闭环
# 点👎时可标注错误类型，形成"收集 bad case → 调参 → 复评"的迭代闭环
ERROR_TYPES = ["", "hallucination", "citation", "figure", "metric", "other"]
ERROR_TYPE_LABELS = {
    "hallucination": "❌ 幻觉",
    "citation": "❌ 引用错误",
    "figure": "❌ 图表识别错误",
    "metric": "❌ 指标提取错误",
    "other": "其他",
}


class FeedbackIn(BaseModel):
    """一次问答的用户打分：👍 / 👎 + 备注 + 错误类型（👎 时可选），用于 bad case 归因。"""

    session_id: str = ""
    message_id: str = ""
    question: str = ""
    answer: str = ""
    rating: str = Field(..., pattern="^(up|down)$")
    comment: str = ""
    error_type: str = Field("", pattern="^(hallucination|citation|figure|metric|other)$")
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
    by_error_type: dict[str, int] = Field(default_factory=dict)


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
