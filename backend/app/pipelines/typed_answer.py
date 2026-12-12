"""结构化答案抽取（借鉴 awesome-ai-apps 的 Agentic Typed RAG）。

原项目让答案按提问类型套用固定 schema，并在证据不足时确定性拒答，避免"用一段
散文回答一个本该是表格式的问题"。科研问答恰好大量是这种形态：

- "这篇论文在 ADE20K 上的 mIoU 是多少" → {dataset, metric, value}
- "用了什么数据集、多大参数量" → {dataset, params}

因此本模块把这类问题的答案再抽一层结构，让前端能表格化呈现、让数值可被机器校验。
它**不替代自然语言答案**，而是附在答案旁边的一份可核对摘要。

实现取舍（诚实标注）：
- 纯规则抽取（`typed-answer-v1`，`extractor="regex"`），零模型、stub 同样可用；
- 抽不到就进 `missing`，**绝不猜数值**；关键字段全空时 `refused=True`，
  与检索层的拒答（`refused` / `REFUSAL_GATE`）区分开——那是"没证据"，这是"有证据但无字段"；
- 每个字段记来源证据编号，便于点击回原文。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TYPED_ANSWER_VERSION = "typed-answer-v1"
EXTRACTOR = "regex"

# 问题类型 → 期望字段（顺序即呈现顺序）
QTYPE_FIELDS: dict[str, tuple[str, ...]] = {
    "metric": ("dataset", "metric", "value"),
    "dataset": ("dataset",),
    "method": ("method",),
    "conclusion": ("conclusion",),
    "general": (),
}

_METRIC_WORDS = (
    "miou", "iou", "map", "top-1", "top-5", "top1", "top5", "accuracy",
    "precision", "recall", "f1", "bleu", "rouge", "meteor", "psnr", "ssim",
    "auc", "wer", "cer", "params", "param", "flops", "gflops", "fps",
    "latency", "准确率", "精确率", "召回率", "f1值", "参数量", "浮点运算",
    "推理速度", "时延", "吞吐",
)

_DATASET_WORDS = (
    "ade20k", "coco", "imagenet", "ilsvrc", "voc", "pascal", "cityscapes",
    "cifar-10", "cifar-100", "cifar", "mnist", "squad", "glue", "kitti",
    "nyu", "sun rgb-d", "lvis", "openimages", "visual genome", "msrvtt",
    "howto100m", "webvid", "kinetics", "ucf-101", "hmdb", "cub-200",
    "oxford-iiit", "places365", "coco-stuff", "scannet", "nuscenes",
)

_METRIC_RE = re.compile(
    r"(?P<name>" + "|".join(sorted(map(re.escape, _METRIC_WORDS), key=len, reverse=True)) + r")"
    r"[\s:：=为约达]{0,4}"
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>%|％|M|G|B|K)?",
    re.I,
)
_DATASET_RE = re.compile(
    r"(?P<name>" + "|".join(sorted(map(re.escape, _DATASET_WORDS), key=len, reverse=True)) + r")(?![\w-])",
    re.I,
)
# 「XX 数据集」/「在 XX 上」：用于捕捉列表外的自定义数据集名
_DATASET_CTX_RE = re.compile(
    r"(?:在|使用|采用|基于)\s*([A-Za-z0-9][A-Za-z0-9\-]{2,20})\s*(?:数据集|数据|上)",
    re.I,
)
_METHOD_RE = re.compile(
    r"(?:提出|采用|使用|设计|基于|构建)(?:了)?\s*([^，。；,.;]{4,40}?)"
    r"(?:方法|框架|网络|模型|架构|机制|策略)",
    re.I,
)
_CONCLUSION_RE = re.compile(
    r"(?:结果表明|实验表明|证明了|说明|结论|综上)(?:了)?\s*([^。；;]{6,80})",
    re.I,
)
_INTENT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"多少|几[个位%]|多大|mIoU|参数量|flops|准确率|精确率|召回率|F1|指标", re.I), "metric"),
    (re.compile(r"数据集|在哪(?:个)?数据|用什么数据|训练数据|测试集", re.I), "dataset"),
    (re.compile(r"怎么(?:做|实现)|如何实现|方法|框架|网络结构|架构|策略", re.I), "method"),
    (re.compile(r"创新|贡献|结论|优劣|局限|不足|改进方向", re.I), "conclusion"),
)

MAX_FIELD_CHARS = 120


@dataclass(frozen=True)
class TypedAnswer:
    qtype: str = "general"
    fields: dict[str, str] = field(default_factory=dict)
    missing: tuple[str, ...] = field(default_factory=tuple)
    sources: dict[str, str] = field(default_factory=dict)
    confidence: float = 0.0
    refused: bool = False
    reason: str = ""

    @property
    def filled(self) -> int:
        return len(self.fields)


def detect_question_type(question: str) -> str:
    """按提问措辞判定期望 schema；判定不出返回 general（不做任何抽取）。"""
    q = (question or "").strip()
    if not q:
        return "general"
    for pattern, qtype in _INTENT_PATTERNS:
        if pattern.search(q):
            return qtype
    return "general"


def _evidence_id_of(block: str) -> str:
    head = block.split("\n", 1)[0]
    hit = re.search(r"\[E?(\d{1,2})\]", head)
    return f"E{hit.group(1)}" if hit else ""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:MAX_FIELD_CHARS]


def _extract_metric(text: str) -> tuple[str, str] | None:
    """取第一个"指标名 + 数值"对；单位不写死，避免把 45.2 说成 45.2%。"""
    hit = _METRIC_RE.search(text)
    if not hit:
        return None
    name = hit.group("name")
    value = hit.group("value")
    unit = hit.group("unit") or ""
    return _clean(name), _clean(f"{value}{unit}")


def _extract_dataset(text: str) -> str:
    hit = _DATASET_RE.search(text)
    if hit:
        return _clean(hit.group("name"))
    ctx = _DATASET_CTX_RE.search(text)
    return _clean(ctx.group(1)) if ctx else ""


def _extract_first(pattern: re.Pattern[str], text: str) -> str:
    hit = pattern.search(text)
    return _clean(hit.group(1)) if hit and hit.group(1) else ""


def build_typed_answer(
    question: str, answer: str, blocks: list[str]
) -> TypedAnswer:
    """抽取结构化字段。

    顺序：先看答案本身（用户已看到的那段话），再用证据块补缺失字段。
    任一字段抽不到就留在 missing，不用别的字段猜。
    """
    qtype = detect_question_type(question)
    expected = QTYPE_FIELDS.get(qtype, ())
    if not expected:
        return TypedAnswer(qtype=qtype)

    # 答案优先，证据块按检索顺序在后面兜底；逐块记录来源编号
    segments: list[tuple[str, str]] = [("answer", answer or "")]
    segments.extend(
        (block.split("\n", 1)[0][:40], block) for block in blocks
    )
    id_by_label = {label: _evidence_id_of(block) for label, block in segments}

    found: dict[str, str] = {}
    sources: dict[str, str] = {}

    for label, text in segments:
        if not text.strip():
            continue
        if "metric" in expected and "metric" not in found:
            pair = _extract_metric(text)
            if pair:
                found["metric"], found["value"] = pair
                sources["metric"] = sources["value"] = id_by_label.get(label, "") or "answer"
        if "dataset" in expected and "dataset" not in found:
            dataset = _extract_dataset(text)
            if dataset:
                found["dataset"] = dataset
                sources["dataset"] = id_by_label.get(label, "") or "answer"
        if "method" in expected and "method" not in found:
            method = _extract_first(_METHOD_RE, text)
            if method:
                found["method"] = method
                sources["method"] = id_by_label.get(label, "") or "answer"
        if "conclusion" in expected and "conclusion" not in found:
            conclusion = _extract_first(_CONCLUSION_RE, text)
            if conclusion:
                found["conclusion"] = conclusion
                sources["conclusion"] = id_by_label.get(label, "") or "answer"

    missing = tuple(f for f in expected if f not in found)
    confidence = round(len(found) / len(expected), 4) if expected else 0.0

    # 关键字段（value/metric/dataset）全空 → 有证据但无字段，确定性拒答
    refused = False
    reason = ""
    if qtype == "metric" and "value" not in found:
        refused = True
        reason = "未在答案与证据中找到可核对的数值，拒绝给出结构化数值"
    elif qtype in ("dataset", "method", "conclusion") and not found:
        refused = True
        reason = f"未在答案与证据中抽取到 {qtype} 字段，拒绝推测"

    return TypedAnswer(
        qtype=qtype,
        fields=found,
        missing=missing,
        sources=sources,
        confidence=confidence,
        refused=refused,
        reason=reason,
    )


def to_report(typed: TypedAnswer) -> dict:
    return {
        "version": TYPED_ANSWER_VERSION,
        "extractor": EXTRACTOR,
        "qtype": typed.qtype,
        "fields": dict(typed.fields),
        "missing": list(typed.missing),
        "sources": dict(typed.sources),
        "confidence": typed.confidence,
        "refused": typed.refused,
        "reason": typed.reason,
    }


def summary_line(typed: TypedAnswer) -> str:
    if typed.qtype == "general":
        return "未识别为结构化问题 → 跳过字段抽取"
    if not typed.fields:
        return f"结构化抽取 {typed.qtype}：无字段（{typed.reason or '证据未提供'}）"
    pairs = "，".join(f"{k}={v}" for k, v in typed.fields.items())
    tail = f"；缺失 {'/'.join(typed.missing)}" if typed.missing else ""
    return f"结构化抽取 {typed.qtype}：{pairs}{tail}"


__all__ = [
    "TYPED_ANSWER_VERSION",
    "QTYPE_FIELDS",
    "TypedAnswer",
    "detect_question_type",
    "build_typed_answer",
    "to_report",
    "summary_line",
]
