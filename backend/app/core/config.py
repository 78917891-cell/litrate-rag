"""集中配置管理。

所有配置一律来自环境变量 / .env，服务启动时统一校验并快速失败。
密钥只存在于环境变量中，绝不硬编码。
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env",),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---------- 服务 ----------
    APP_ENV: Literal["dev", "test", "prod"] = "dev"
    LOG_LEVEL: str = "INFO"
    # 命名配置预设（high_quality / fast / debug）：留空=不改任何参数。
    # 生效方式见 core/profiles.py，CLI 的 -s 与这里的 .env 走同一套应用逻辑。
    PROFILE: str = ""
    API_PREFIX: str = "/api/v1"
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # ---------- 存储 ----------
    DATA_DIR: Path = REPO_ROOT / "data"
    MAX_UPLOAD_MB: int = 80

    # ---------- PDF 解析 ----------
    PDF_PARSER: Literal["auto", "mineru", "pymupdf"] = "auto"
    MINERU_BIN: str = "magic-pdf"
    PARSE_TIMEOUT_S: int = 900

    # ---------- Embedding ----------
    EMBED_PROVIDER: Literal["auto", "bge_m3", "dashscope", "hash"] = "auto"
    EMBED_MODEL: str = "BAAI/bge-m3"
    EMBED_DIM: int = 1024
    EMBED_DEVICE: str = "cuda"

    # ---------- Reranker ----------
    RERANK_PROVIDER: Literal["auto", "bge_reranker", "dashscope", "none"] = "auto"
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
    RERANK_DEVICE: str = "cuda"

    # ---------- LLM / VLM ----------
    LLM_PROVIDER: Literal["auto", "openai_compat", "stub"] = "auto"
    LLM_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "qwen-plus"
    VLM_MODEL: str = "qwen2.5-vl-72b-instruct"
    REQUEST_TIMEOUT_S: int = 90
    # 模型 API 429/5xx/超时的重试次数（指数退避 + 抖动）
    LLM_MAX_RETRIES: int = 4

    # ---------- 向量库 ----------
    QDRANT_MODE: Literal["local", "memory", "server"] = "local"
    QDRANT_URL: str = ""

    # ---------- 检索 ----------
    TOP_K_DENSE: int = 30
    TOP_K_SPARSE: int = 30
    RRF_K: int = 60
    RERANK_TOP_K: int = 6
    # 证据组装的总 token 预算：超了就按相关性截断，防止 VLM/LLM 上下文溢出
    EVIDENCE_TOKEN_BUDGET: int = 3200
    # 证据置信门控：精排分低于「最高分 × 该比例」的候选直接丢弃（不送 VLM/生成），
    # 降低噪声证据被强行生成答案的风险；设为 0 关闭门控。普通 RAG 常因无门控而召回无关段落。
    EVIDENCE_CONFIDENCE_GATE: float = 0.10
    # 低置信自适应补召回：门控后证据过少 / 最高精排分过低时，按更大深度重召回一次。
    # 纯规则触发，不调用 LLM；设为 0/False 可关闭。
    ADAPTIVE_RECALL_ENABLED: bool = True
    ADAPTIVE_RECALL_MIN_EVIDENCE: int = 2
    ADAPTIVE_RECALL_SCORE_THRESHOLD: float = 0.20
    ADAPTIVE_RECALL_DEPTH_FACTOR: int = 2
    MAX_VLM_FIGURES: int = 3
    # 回答阶段送 VLM 的图数量上限：按问题相关性动态选图，不再固定取前三张
    MAX_VLM_FIGURES_PER_ANSWER: int = 5
    # 轻量 MaxSim 近似重排（借鉴 ColBERT late interaction 的机制形状，非 ColBERT）：
    # 精排后融合一路逐词最大相似度，专补 mIoU / Swin-B / Fig.3 这类精确术语。
    # 纯规则、无模型；权重 0 关闭。融合只改最终排序，不改 rerank_score 与门控口径。
    MAXSIM_RERANK_ENABLED: bool = True
    MAXSIM_BLEND_WEIGHT: float = 0.15
    # 句子级上下文压缩（Contextual Compression 轻量版）：送生成前按 query 词面命中
    # 与图/表锚点保留相关句，先于 token 预算截断；纯规则、stub 可用。
    # 只改 prompt 文本，不动证据原文，引用逐字校验口径不变。
    CONTEXT_COMPRESSION_ENABLED: bool = True
    CONTEXT_COMPRESSION_MAX_SENTENCES: int = 6
    # 免检索意图判断（借鉴 OpenViking 的 0-query 分支）：问候/能力询问等
    # 无需文献的输入直接跳过 embedding+BM25+精排，确定性回复；与拒答严格区分。
    NO_RETRIEVE_ENABLED: bool = True
    # QUICK / THINKING 分级检索（借鉴 OpenViking）：simple 问题 QUICK 跳过 CrossEncoder
    # 精排直接用融合序；complex/cross_paper 才 THINKING 按 QUICK_DEPTH_FACTOR 加深召回再精排。
    RETRIEVAL_MODE_ENABLED: bool = True
    RETRIEVAL_QUICK_DEPTH_FACTOR: int = 2
    # L0 摘要前置路由（借鉴 OpenViking 先读摘要再读正文）：cross_paper 且候选≥N 篇时，
    # 先用论文 abstract 词面筛篇，只对入选论文做下游召回；纯规则、失败回退全量。
    L0_ROUTING_ENABLED: bool = True
    L0_ROUTING_MAX_KEEP: int = 4
    # HyDE 假设文档检索（借鉴 HyDE RAG）：LLM 先写一段"假设的英文论文片段"，
    # 用它而非原问题做向量召回，桥接中文提问与英文论文库的语义错位。
    # 独立 Prompt hyde-v1；stub/失败自动跳过，回退到原稠密召回。
    HYDE_ENABLED: bool = True

    # ---------- 反馈闭环 ----------
    # 差评里的检索词复用：最少 2 条相似差评支持、只看最近 30 天、最多追加 3 个词。
    FEEDBACK_SIGNAL_ENABLED: bool = True
    FEEDBACK_SIGNAL_WINDOW_DAYS: int = 30
    FEEDBACK_SIGNAL_MIN_SUPPORT: int = 2
    FEEDBACK_SIGNAL_MAX_TERMS: int = 3

    # ---------- Agentic 证据门禁 ----------
    # LLM 判断证据是否充分；不足时改写查询二次检索。stub/失败自动跳过。
    AGENTIC_SUFFICIENCY_ENABLED: bool = True
    # 逐条证据分级：剔除 irrelevant 证据，全部剔除时拒答且不调用生成模型。
    # 独立 Prompt grading-v1；stub/解析失败时保留全部证据，不打断回答。
    EVIDENCE_GRADING_ENABLED: bool = True
    # 拒答文案的开关：无证据或分级后无可用证据时生效（确定性判断，不依赖模型）
    REFUSAL_GATE_ENABLED: bool = True
    # 生成后忠实度校验（Self-RAG 思路）：独立 Prompt faithfulness-v1 判断答案是否
    # 被证据支撑、是否回答了问题。只写 trace/响应字段，不改写答案；stub/失败跳过。
    FAITHFULNESS_CHECK_ENABLED: bool = True
    # 答案层轻量反思（Reflexion / Self-RAG 思路）：答案不充分时带缺失要点再检索并重生一次。
    # 严格限 1 轮；stub/失败自动跳过；independent Prompt reflexion-v1。
    REFLEXION_ENABLED: bool = True
    # 逐句主张核查（Trustworthy RAG 思路）：把答案拆成独立主张，逐条定位证据块并标
    # supported/partial/unsupported。纯规则 claim-lex-v1，零模型，stub 同样生效；
    # 只写报告不改写答案。与 faithfulness 互补：那个判整体，这个指出哪句没出处。
    CLAIM_CHECK_ENABLED: bool = True
    # 结构化答案抽取（Typed RAG 思路）：按提问类型套用固定字段（dataset/metric/value 等），
    # 抽不到就标缺失、关键字段全空则确定性拒答。规则 typed-answer-v1，绝不猜数值。
    TYPED_ANSWER_ENABLED: bool = True
    # RCS 语境化摘要（借鉴 paper-qa）：逐块抽关键句 + 打 1–10 分，再按 cutoff 筛选。
    # 摘要一律取原文句子（不改写），否则 citation_check 的逐字校验会全线失效。
    CONTEXTUAL_SUMMARY_ENABLED: bool = True
    CONTEXTUAL_SUMMARY_MAX_SENTENCES: int = 2
    # 相关度阈值（1–10，inclusive）。默认 1.0 = 全部保留，与 paper-qa 默认一致；
    # 调高才真的裁。全部低于阈值时守底留最高分 1 条，不让 RCS 自己造出拒答。
    EVIDENCE_RELEVANCE_CUTOFF: float = 1.0
    # 最终进答案的来源数上限（与 RERANK_TOP_K 这个候选数分开控制，对应 paper-qa 的
    # evidence_k ≠ answer_max_sources）。0 表示不额外裁剪。
    ANSWER_MAX_SOURCES: int = 6
    # 证据来源标记：给每条证据/引用标 source_kind 与 used_images，
    # 让「这条结论是看图得出的还是读正文得出的」在响应与前端可查。
    EVIDENCE_SOURCE_TAGGING_ENABLED: bool = True
    # 证据胶囊（借鉴 ragvia）：把一次回答的证据固化成带 hash 的可审计对象。
    # PERSIST 为真时落盘到 DATA_DIR/capsules/，同内容不会重复写（id 由内容指纹派生）。
    EVIDENCE_CAPSULE_ENABLED: bool = True
    EVIDENCE_CAPSULE_PERSIST: bool = True
    # ---------- 可观测性 ----------
    # 只影响埋点与告警阈值，不改变检索/生成结果；告警只写事件，不阻断请求。
    OBS_ENABLED: bool = True
    OBS_SLOW_MS: int = 3000
    OBS_TOKEN_UTILIZATION: float = 0.9
    # 降级事件是否同时产生告警（1=告警，0=只记录）
    OBS_DEGRADE_ALERT: int = 1

    # 落盘缓存：解析结果 + embedding，重复上传同一篇论文可秒加载
    CACHE_ENABLED: bool = True

    # ------------------------------------------------------------------
    # 校验
    # ------------------------------------------------------------------
    @field_validator("API_PREFIX")
    @classmethod
    def _check_prefix(cls, v: str) -> str:
        if not v.startswith("/") or v.endswith("/"):
            raise ValueError("API_PREFIX 必须以 / 开头且不能以 / 结尾")
        return v

    @field_validator("MAX_UPLOAD_MB", "EMBED_DIM", "REQUEST_TIMEOUT_S", "MAX_VLM_FIGURES_PER_ANSWER")
    @classmethod
    def _check_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("该配置项必须为正整数")
        return v

    @field_validator(
        "ADAPTIVE_RECALL_MIN_EVIDENCE", "ADAPTIVE_RECALL_DEPTH_FACTOR",
        "FEEDBACK_SIGNAL_WINDOW_DAYS", "FEEDBACK_SIGNAL_MIN_SUPPORT",
        "FEEDBACK_SIGNAL_MAX_TERMS", "CONTEXT_COMPRESSION_MAX_SENTENCES",
        "RETRIEVAL_QUICK_DEPTH_FACTOR", "L0_ROUTING_MAX_KEEP",
    )
    @classmethod
    def _check_adaptive_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("自适应/反馈配置的数量必须为正整数")
        return v

    @field_validator("EVIDENCE_CONFIDENCE_GATE", "ADAPTIVE_RECALL_SCORE_THRESHOLD", "MAXSIM_BLEND_WEIGHT")
    @classmethod
    def _check_ratio(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("比例配置必须在 0~1 之间")
        return v

    @field_validator("TOP_K_DENSE", "TOP_K_SPARSE", "RERANK_TOP_K")
    @classmethod
    def _check_topk(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("召回/精排数量必须为正整数")
        return v

    @field_validator("PROFILE")
    @classmethod
    def _check_profile(cls, v: str) -> str:
        # 延迟导入：profiles 反向依赖 Settings，模块级导入会成环
        from app.core.profiles import PROFILE_NAMES, normalize

        name = normalize(v)
        if name and name not in PROFILE_NAMES:
            raise ValueError(
                f"未知配置预设「{v}」，可选：{', '.join(PROFILE_NAMES)}（留空=不改任何参数）"
            )
        return name

    @field_validator("OBS_SLOW_MS")
    @classmethod
    def _check_obs_slow(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("慢请求告警阈值必须为正数")
        return v

    @field_validator("OBS_TOKEN_UTILIZATION")
    @classmethod
    def _check_obs_token(cls, v: float) -> float:
        if not 0.0 < v <= 1.0:
            raise ValueError("token 预算告警比例必须在 0~1 之间")
        return v

    @field_validator("EVIDENCE_RELEVANCE_CUTOFF")
    @classmethod
    def _check_cutoff(cls, v: float) -> float:
        # 打分是 1–10 分制，cutoff 落在区间外会变成「全裁」或「永远不裁」的隐式行为
        if not 1.0 <= v <= 10.0:
            raise ValueError("证据相关度阈值必须在 1~10 之间（1=全留，10=只留最相关）")
        return v

    @field_validator("ANSWER_MAX_SOURCES")
    @classmethod
    def _check_max_sources(cls, v: int) -> int:
        if v < 0 or v > 20:
            raise ValueError("最终来源数上限必须在 0~20 之间（0 表示不裁剪）")
        return v

    @model_validator(mode="after")
    def _derive_paths(self) -> "Settings":
        # 环境变量里留空时退回默认值。
        # 注意：`DATA_DIR=`（空串）会被 pydantic 解析成 Path("")，而 Path("") == Path(".")，
        # str() 出来是 "." 而非空串——只判空串会让数据静默落到「当前工作目录」，
        # 在 backend/ 下直跑脚本时数据就跑到 backend/data/ 去了，与仓库根 data/ 分裂。
        if str(self.DATA_DIR).strip() in ("", "."):
            object.__setattr__(self, "DATA_DIR", REPO_ROOT / "data")

        if self.RERANK_TOP_K > self.TOP_K_DENSE:
            raise ValueError("RERANK_TOP_K 不能大于 TOP_K_DENSE")

        # 百炼兼容端点缺失协议时自动补 https
        if self.LLM_BASE_URL and not self.LLM_BASE_URL.startswith(("http://", "https://")):
            object.__setattr__(self, "LLM_BASE_URL", f"https://{self.LLM_BASE_URL}")
        return self

    # ------------------------------------------------------------------
    # 派生路径
    # ------------------------------------------------------------------
    @property
    def upload_dir(self) -> Path:
        return self.DATA_DIR / "storage" / "papers"

    @property
    def asset_dir(self) -> Path:
        return self.DATA_DIR / "storage" / "assets"

    @property
    def parse_dir(self) -> Path:
        return self.DATA_DIR / "storage" / "parsed"

    @property
    def db_path(self) -> Path:
        return self.DATA_DIR / "literag.db"

    @property
    def qdrant_path(self) -> Path:
        return self.DATA_DIR / "qdrant"

    @property
    def devlog_dir(self) -> Path:
        return self.DATA_DIR / "devlogs"

    @property
    def capsule_dir(self) -> Path:
        """证据胶囊落盘目录（运行时生成物，随 data/ 一起忽略）。"""
        return self.DATA_DIR / "capsules"

    @property
    def obs_path(self) -> Path:
        """结构化观测事件流（JSONL，一行一事件）；目录由 DATA_DIR 统一创建。"""
        return self.DATA_DIR / "observability.jsonl"

    def ensure_dirs(self) -> None:
        for p in (
            self.DATA_DIR,
            self.upload_dir,
            self.asset_dir,
            self.parse_dir,
            self.db_path.parent,
            self.qdrant_path,
            self.devlog_dir,
            self.capsule_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)

    @property
    def is_prod(self) -> bool:
        return self.APP_ENV == "prod"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # lru_cache 会屏蔽 os.environ 的运行时改动，测试/CLI 里可显式 reload
    settings = Settings()
    # 预设在这里落地，而不是只在 CLI 里认 -s：`.env` 写 PROFILE=fast 时
    # 走 API 的网页端与 CLI 拿到的是同一套生效参数。
    if settings.PROFILE:
        from app.core.profiles import apply_profile

        settings, _ = apply_profile(settings, settings.PROFILE)
    return settings


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


def load_env_file(path: Path | None = None) -> None:
    """CLI 场景：显式加载 .env 到进程环境。"""
    target = path or (REPO_ROOT / "backend" / ".env")
    if not target.exists():
        return
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
