"""文献六维评分（借鉴 nature-skills/nature-literature-pipeline 的 scoring-system）。

用于 30→5 粗筛阶段：每篇论文按六个加权维度打分（0-100），总分重算不信子代理算术，
主题匹配分 <10 一票否决（防止"顶刊但不相关"的论文混进来）。

原仓库维度与权重：
  1 主题匹配 35 / 2 方法价值 20 / 3 期刊来源 15 / 4 研究网络 10 / 5 应用工程 10 / 6 档案价值 10

本地化改造（竞赛项目无真实子代理、无 tracked authors 配置）：
- 每个维度由**可核验的文本信号**驱动，命中即给分，未命中给 0，不靠 LLM 自由发挥；
- 总分一律本地重算，输入若带 total 字段一律忽略（对应原仓库"recalculate, don't trust arithmetic"）；
- 一票否决用 gate 字段显式表达，不静默丢弃；
- 纯函数、零 IO、零联网、stub 可用。

调用方传 PaperSignals（从论文标题/摘要/元数据抽取的布尔或计数信号），
模块不假设任何具体论文内容。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

PAPER_SCORING_VERSION = "paper-scoring-lex-v1"

# 权重手工写死，与来源文档一致；总分上限 100
WEIGHTS = {
    "topic": 35,
    "method": 20,
    "journal": 15,
    "network": 10,
    "applied": 10,
    "archival": 10,
}

# 主题分一票否决线（来源文档：<10 auto-rejected）
TOPIC_GATE = 10


@dataclass(frozen=True)
class PaperSignals:
    """从论文文本/元数据抽取的可核验信号。"""

    paper_id: str = ""
    title: str = ""
    # 主题匹配：核心问题关键词命中数
    topic_keyword_hits: int = 0
    # 方法价值：是否描述实验设计/分析方法
    has_experiment_design: bool = False
    has_analysis_method: bool = False
    # 期刊来源：是否顶会/顶刊（由调用方按 26 规则判定后传入）
    venue_tier: str = ""  # "top" / "normal" / ""
    # 研究网络：是否命中关注的作者/机构
    tracked_author_hit: bool = False
    tracked_institution_hit: bool = False
    # 应用工程：是否含协议/数据集/benchmark
    has_protocol: bool = False
    has_dataset: bool = False
    has_benchmark: bool = False
    # 档案价值：是否综述/基础/教学价值
    is_survey: bool = False
    is_foundational: bool = False
    is_teaching: bool = False


@dataclass(frozen=True)
class PaperScore:
    """单篇论文的六维评分结果。"""

    version: str = PAPER_SCORING_VERSION
    paper_id: str = ""
    title: str = ""
    scores: dict[str, int] = field(default_factory=dict)
    total: int = 0
    gate: str = "pass"  # "pass" / "rejected"
    rationale: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["scores"] = dict(self.scores)
        return d


def _score_topic(s: PaperSignals) -> int:
    # 每命中一个主题词 7 分，封顶 35
    return min(WEIGHTS["topic"], 7 * max(0, s.topic_keyword_hits))


def _score_method(s: PaperSignals) -> int:
    # 实验设计 12 + 分析方法 8，封顶 20
    return min(WEIGHTS["method"], (12 if s.has_experiment_design else 0) + (8 if s.has_analysis_method else 0))


def _score_journal(s: PaperSignals) -> int:
    return WEIGHTS["journal"] if s.venue_tier == "top" else (7 if s.venue_tier == "normal" else 0)


def _score_network(s: PaperSignals) -> int:
    # 原仓库强调：不是看名气，是看是否命中调用方关注的作者/机构
    return min(WEIGHTS["network"], (6 if s.tracked_author_hit else 0) + (4 if s.tracked_institution_hit else 0))


def _score_applied(s: PaperSignals) -> int:
    return min(WEIGHTS["applied"], 4 * sum((s.has_protocol, s.has_dataset, s.has_benchmark)))


def _score_archival(s: PaperSignals) -> int:
    return min(WEIGHTS["archival"], 4 * sum((s.is_survey, s.is_foundational, s.is_teaching)))


def score_paper(signals: PaperSignals) -> PaperScore:
    """给单篇论文打分，总分本地重算，主题分低于门槛则 gate=rejected。"""
    scores = {
        "topic": _score_topic(signals),
        "method": _score_method(signals),
        "journal": _score_journal(signals),
        "network": _score_network(signals),
        "applied": _score_applied(signals),
        "archival": _score_archival(signals),
    }
    # 每维封顶自检：任何维度越界都钳回权重上限（防止调用方改权重后越界）
    for k, w in WEIGHTS.items():
        scores[k] = max(0, min(w, scores[k]))
    total = sum(scores.values())  # 重算，不信任何外部传入的 total

    gate = "rejected" if scores["topic"] < TOPIC_GATE else "pass"
    rationale = (
        f"主题匹配 {scores['topic']}/{WEIGHTS['topic']}；"
        f"方法 {scores['method']}/{WEIGHTS['method']}；"
        f"来源 {scores['journal']}/{WEIGHTS['journal']}；"
        f"网络 {scores['network']}/{WEIGHTS['network']}；"
        f"应用 {scores['applied']}/{WEIGHTS['applied']}；"
        f"档案 {scores['archival']}/{WEIGHTS['archival']}"
    )
    return PaperScore(
        paper_id=signals.paper_id,
        title=signals.title,
        scores=scores,
        total=total,
        gate=gate,
        rationale=rationale,
    )


def rank_papers(signals_list: list[PaperSignals]) -> list[PaperScore]:
    """批量评分并排序：一票否决的排末尾，其余按总分降序。"""
    scored = [score_paper(s) for s in signals_list]
    return sorted(scored, key=lambda p: (p.gate == "rejected", -p.total, p.paper_id))
