"""RAG 失败诊断门诊：把 Bad Case 归入 P01–P16 模式并给出最小结构性修复。

借鉴 awesome-llm-apps 的 rag_failure_diagnostics_clinic，但做了两点本地化：
1. 规则优先、离线可跑——没有 API Key 也能给出确定归因，不伪造 LLM 结论；
2. 修复建议对准 Literag 现有模块（证据门禁、分块、VLM、评测口径），不说空话。

可选 LLM 精修只在显式 --llm 且模型可用时执行；失败一律回退规则结论。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from app.adapters.llm import ChatMessage, TextPart

CLINIC_VERSION = "clinic-v1"


@dataclass(frozen=True)
class Pattern:
    name: str
    symptom: str
    minimal_fix: str


# 16 类可复用失败模式：P01–P12 沿用原项目，P13–P16 为本项目按实际 Bad Case 补充
FAILURE_PATTERNS: dict[str, Pattern] = {
    "P01": Pattern("接地漂移 / 幻觉", "答案 confident 但与证据矛盾或含证据外数字",
                   "收紧 EVIDENCE_CONFIDENCE_GATE，开启 grading-v1 拒答门禁；复核数值保真率"),
    "P02": Pattern("分块边界 / 定位错误", "关键事实跨块截断、页码或章节定位错",
                   "调 MAX_PARENT_CONTEXT 与 chunk overlap；用 reindex 重建索引后复跑同题"),
    "P03": Pattern("Embedding 不匹配", "余弦高分但语义无关，换模型后检索质量突变",
                   "核对 embedding identity（provider:model:dim）；身份变化必须重建集合"),
    "P04": Pattern("索引陈旧 / 偏斜", "源文献已更新但检索仍是旧内容、某些论文完全召回不到",
                   "执行 app.cli reindex -p <paper_id>；核对 BM25 与 Qdrant 文档数是否一致"),
    "P05": Pattern("查询改写 / 路由错位", "改写或多轮指代消解后问偏，命中错误论文",
                   "检查 query_rewrite stage 文本；用 -p 限定 paper_ids 缩小路由范围"),
    "P06": Pattern("长链推理漂移", "多步对比题后段丢失前段约束",
                   "拆成子问题分别检索，用 /compare 接口做结构化对比而非长答案硬扛"),
    "P07": Pattern("工具调用 / 图表证据失配", "图表问答引用的图号与内容不符或 VLM 无图可用",
                   "检查 figure_selection 选图分数与 MAX_VLM_FIGURES_PER_ANSWER；核对图片资源路径"),
    "P08": Pattern("会话记忆缺失", "多轮追问丢失上一轮限定条件",
                   "把关键限定写入 history 再问；检查 query_rewrite 是否正确消解指代"),
    "P09": Pattern("评测盲区", "测试通过但真实问题失败、指标口径与题集不匹配",
                   "把该问题加入 20 题评测集，跑 eval-diff 自比后再改 Prompt"),
    "P10": Pattern("启动顺序 / 依赖未就绪", "服务启动初期 5xx 或 Qdrant 文件锁冲突",
                   "确认 ensure_dirs 与 BM25 重建在服务前完成；Qdrant 入库期间不要起第二个进程"),
    "P11": Pattern("环境配置漂移", "本地正常、换机后降级或报缺 Key",
                   "对照 .env.example 检查 EMBED_PROVIDER / QDRANT_MODE；用 cli info 查实际能力"),
    "P12": Pattern("多论文 / 多请求串扰", "两篇论文的答案混在一起或并发下状态错乱",
                   "检查 paper_ids 过滤与 session_id；开启冲突检测核对跨论文指标"),
    "P13": Pattern("有证据却敷衍作答", "证据已含明确答案，回复却说资料不足或无法确定",
                   "用 claim-check-v1 复核该证据是否被误判为未支撑；复核 EVIDENCE_CONFIDENCE_GATE 是否过紧"),
    "P14": Pattern("数值漂移 / 单位错配", "数值与原文不符，或百分比与小数混用（45.2 与 0.452）",
                   "用 typed-answer-v1 的 value 字段与证据做数值比对；指标抽取统一单位后再入库"),
    "P15": Pattern("引用错配", "引用了 [E3] 但内容其实来自 E5，或页码与内容对不上",
                   "跑 citation_check 定位被丢弃的引用；用 claim-check-v1 的 citation_matched=false 找错配句"),
    "P16": Pattern("证据预算裁空导致拒答", "证据本来够用，却被分级或预算裁掉后整体拒答",
                   "复核 evidence_grading 的 irrelevant 判定与证据预算；用 -p 锁定单篇缩小召回面"),
}

# 用户点踩时选的错误类型 → 主模式（都是 Literag 真实使用的枚举）
ERROR_TYPE_TO_PATTERN = {
    "hallucination": "P01",
    "citation": "P02",
    "figure": "P07",
    "metric": "P09",
    "other": "P09",
}

# 关键词只作候选/兜底，不轻易覆盖用户显式选择的错误类型
_KEYWORD_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"切块|分块|截断|跨页|页码|图号", re.I), "P02"),
    (re.compile(r"召回|检索不到|没找到|dense_recall|bm25", re.I), "P04"),
    (re.compile(r"改写|路由|检索词|指代", re.I), "P05"),
    (re.compile(r"多轮|上一轮|上下文|会话", re.I), "P08"),
    (re.compile(r"图|表格|图表|vlm|ocr|公式渲染", re.I), "P07"),
    (re.compile(r"启动|超时|5xx|锁|并发", re.I), "P10"),
    (re.compile(r"配置|api.?key|环境变量|降级|换机器", re.I), "P11"),
    (re.compile(r"多篇|两篇|串论文|混淆|冲突", re.I), "P12"),
    (re.compile(r"指标|数值|mIoU|准确率|百分比|%", re.I), "P09"),
    (re.compile(r"幻觉|编造|没有出处|证据不足", re.I), "P01"),
    # P13–P16 的关键词刻意避开前十类的词面，且追加在末尾，不改变既有归因顺序
    (re.compile(r"敷衍|明明(?:提到|写了|有)|资料不足|无法确定|说没有", re.I), "P13"),
    (re.compile(r"单位|百分比|小数|数值(?:对不上|不符|漂移)|差一点", re.I), "P14"),
    (re.compile(r"引用错|张冠李戴|编号(?:对不上|错)|出处(?:错|不对)", re.I), "P15"),
    (re.compile(r"拒答|整体说(?:没有|不足)|被裁|预算", re.I), "P16"),
]

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


@dataclass(frozen=True)
class Diagnosis:
    primary: str
    name: str
    reason: str
    minimal_fix: str
    secondary: list[str]

    def to_dict(self) -> dict:
        return {
            "primary": self.primary,
            "name": self.name,
            "reason": self.reason,
            "minimal_fix": self.minimal_fix,
            "secondary": list(self.secondary),
        }


def _candidate_patterns(record: dict[str, Any]) -> list[str]:
    text = " ".join(
        str(record.get(k) or "")
        for k in ("comment", "question", "error_type")
    )
    out: list[str] = []
    for regex, pattern in _KEYWORD_RULES:
        if regex.search(text) and pattern not in out:
            out.append(pattern)
    return out


def diagnose(record: dict[str, Any]) -> Diagnosis:
    """规则归因：用户错误类型优先，其次关键词；不调用任何模型。"""
    error_type = str(record.get("error_type") or "").strip().lower()
    candidates = _candidate_patterns(record)
    primary = ERROR_TYPE_TO_PATTERN.get(error_type)
    reason = f"用户标注错误类型「{error_type}」"
    if not primary:
        primary = candidates[0] if candidates else "P09"
        reason = "未标注错误类型，按文本关键词归因" if candidates else "信息不足，归入评测盲区待补充"
    pattern = FAILURE_PATTERNS[primary]
    secondary = [p for p in candidates if p != primary][:2]
    return Diagnosis(
        primary=primary,
        name=pattern.name,
        reason=reason,
        minimal_fix=pattern.minimal_fix,
        secondary=secondary,
    )


def diagnose_many(records: list[dict[str, Any]]) -> dict:
    items: list[dict] = []
    by_pattern: dict[str, int] = {}
    for record in records:
        d = diagnose(record)
        by_pattern[d.primary] = by_pattern.get(d.primary, 0) + 1
        items.append({
            "feedback_id": str(record.get("feedback_id") or ""),
            "question": str(record.get("question") or "")[:160],
            "comment": str(record.get("comment") or "")[:200],
            "error_type": str(record.get("error_type") or ""),
            **d.to_dict(),
        })
    return {
        "version": CLINIC_VERSION,
        "total": len(items),
        "by_pattern": by_pattern,
        "items": items,
    }


REFINE_SYSTEM = """你是 RAG 故障归因助手。只能在给定模式 ID 中选择一个主模式，
并给出一条最小结构性修复建议。不要输出模式清单之外的 ID，不要泛泛建议"换个更好的模型"。
输出严格 JSON：{"primary": "Pxx", "minimal_fix": "一句话"}"""


def build_refine_messages(record: dict[str, Any], diagnosis: Diagnosis) -> list[ChatMessage]:
    body = (
        f"【问题】{record.get('question', '')}\n"
        f"【用户备注】{record.get('comment', '')}\n"
        f"【错误类型】{record.get('error_type', '')}\n"
        f"【规则初判】{diagnosis.primary} {diagnosis.name}\n"
        "可选模式：" + "；".join(
            f"{k}={v.name}" for k, v in FAILURE_PATTERNS.items()
        )
    )
    return [ChatMessage.system(REFINE_SYSTEM), ChatMessage.user(TextPart(body))]


def parse_refinement(text: str, fallback: Diagnosis) -> Diagnosis:
    """LLM 精修只在输出合法且模式 ID 存在时生效，否则原样返回规则结论。"""
    raw = _FENCE_RE.sub("", (text or "").strip()).strip()
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return fallback
    if not isinstance(data, dict):
        return fallback
    primary = str(data.get("primary") or "").strip().upper()
    if primary not in FAILURE_PATTERNS:
        return fallback
    fix = str(data.get("minimal_fix") or "").strip()[:300]
    if not fix:
        return fallback
    pattern = FAILURE_PATTERNS[primary]
    return Diagnosis(
        primary=primary,
        name=pattern.name,
        reason=f"{fallback.reason}；LLM 精修",
        minimal_fix=fix,
        secondary=fallback.secondary,
    )


__all__ = [
    "CLINIC_VERSION", "FAILURE_PATTERNS", "Diagnosis", "build_refine_messages",
    "diagnose", "diagnose_many", "parse_refinement",
]
