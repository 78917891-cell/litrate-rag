"""证据冲突检测：多篇论文结论/指标不一致时显式提示，而不是静默融合成一个结论。

学术场景刚需。普通 RAG 的典型失效模式是：论文 A 报 85.2 mAP、论文 B 报 78.1 mAP，
被揉成一句"性能约 80%"——读者完全看不出这里有分歧，也不敢引用。
本项目选择把分歧摆到台面上，并要求模型说明差异可能来自哪里。

检测策略（刻意保守，宁缺毋滥——误报比漏报更伤可信度）：
1. 指标冲突：同一指标族在不同论文出现不同数值。
2. 立场冲突：两篇论文对同一基准数据集给出极性相反的结论（一方 outperform、一方 underperform）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 数值 + 单位；单位两侧加字母哨兵，避免 "heatmap" 里的 "map"、"according" 里的 "acc" 被误命中
METRIC_RE = re.compile(
    r"(?P<val>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|(?<![A-Za-z])(?:mAP|IoU|F1|PSNR|SSIM|BLEU|accuracy|acc|score)(?![A-Za-z]))",
    re.IGNORECASE,
)

# 反向写法："an accuracy of 91.4" / "mAP is 78.1"。
# 只认明确的分隔词，避免 "accuracy on 3 datasets" 把数据集个数当指标值；
# 数值后紧跟 % 的跳过（那种情况由 METRIC_RE 按百分比处理，避免重复计数）。
METRIC_REVERSE_RE = re.compile(
    r"(?<![A-Za-z])(?P<unit>mAP|IoU|F1|PSNR|SSIM|BLEU|accuracy|acc|score)(?![A-Za-z])"
    r"\s*(?:of|:|=|is|was|at)\s*(?P<val>\d+(?:\.\d+)?)(?!\s*%)",
    re.IGNORECASE,
)

SUPERIOR_MARKERS = (
    "outperform", "surpass", "better than", "state-of-the-art",
    "state of the art", "sota", "superior", "highest",
)
INFERIOR_MARKERS = (
    "underperform", "worse than", "fall behind", "falls behind",
    "inferior", "lags behind", "lower than", "trails",
)

# 常见基准数据集/基准名，用于判断两篇论文是否在聊同一件事
BENCHMARKS = (
    "coco", "imagenet", "ade20k", "cityscapes", "voc", "kitti", "nuscenes",
    "squad", "glue", "ms-marco", "scidocs", "pubmed", "arxiv", "wmt",
    "librispeech", "voxceleb", "laion", "openimages", "things",
)
BENCHMARK_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(BENCHMARKS) + r")(?![A-Za-z])", re.IGNORECASE)

# 同义指标归一（避免 acc / accuracy 被当成两个指标）
UNIT_ALIASES = {
    "acc": "accuracy",
    "mAP": "mAP",
}


@dataclass
class ConflictPaper:
    paper_id: str
    paper_title: str
    page: int
    evidence_id: str


@dataclass
class ConflictNote:
    conflict_id: str
    kind: str  # metric | stance
    topic: str
    detail: str
    papers: list[ConflictPaper] = field(default_factory=list)


def _norm_unit(unit: str) -> str:
    u = unit.strip()
    if u == "%":
        return "%"
    return UNIT_ALIASES.get(u, u.lower())


def _iter_metrics(text: str):
    """产出 (归一化单位, 数值)，兼容 "85.2 mAP" 与 "an accuracy of 91.4" 两种写法。"""
    for m in METRIC_RE.finditer(text or ""):
        yield _norm_unit(m.group("unit")), float(m.group("val"))
    for m in METRIC_REVERSE_RE.finditer(text or ""):
        yield _norm_unit(m.group("unit")), float(m.group("val"))


def _metric_conflicts(evidences) -> list[ConflictNote]:
    """同一指标族在不同论文出现不同数值 → 指标冲突。"""
    per_unit: dict[str, dict[str, tuple[float, object]]] = {}
    for ev in evidences:
        for unit, val in _iter_metrics(ev.text or ""):
            # 同一篇同一指标只记第一次出现，避免同篇重复刷屏
            per_unit.setdefault(unit, {}).setdefault(ev.paper_id, (val, ev))

    notes: list[ConflictNote] = []
    for unit, per_paper in per_unit.items():
        if len(per_paper) < 2:
            continue
        values = {pid: v for pid, (v, _) in per_paper.items()}
        if max(values.values()) - min(values.values()) < 1e-9:
            continue  # 数值一致，不构成冲突
        parts = []
        papers: list[ConflictPaper] = []
        for pid, (val, ev) in per_paper.items():
            suffix = "" if unit == "%" else f" {unit}"
            parts.append(f"《{ev.paper_title or pid}》报告 {val:g}{suffix}")
            papers.append(
                ConflictPaper(
                    paper_id=pid,
                    paper_title=ev.paper_title,
                    page=ev.page,
                    evidence_id=ev.evidence_id,
                )
            )
        notes.append(
            ConflictNote(
                conflict_id=f"c{len(notes) + 1}",
                kind="metric",
                topic=f"{unit} 指标",
                detail=(
                    f"多篇论文的 {unit} 数值不一致：{'；'.join(parts)}。"
                    "差异可能来自数据集或训练设置不同，请以原文为准。"
                ),
                papers=papers,
            )
        )
    return notes


def _benchmarks_of(text: str) -> set[str]:
    return {m.group(1).lower() for m in BENCHMARK_RE.finditer(text or "")}


def _stance_conflicts(evidences) -> list[ConflictNote]:
    """两篇论文对同一基准给出极性相反的结论 → 立场冲突。"""
    superior: dict[str, tuple[object, set[str]]] = {}
    inferior: dict[str, tuple[object, set[str]]] = {}
    for ev in evidences:
        low = (ev.text or "").lower()
        benches = _benchmarks_of(low)
        if any(k in low for k in SUPERIOR_MARKERS):
            superior[ev.paper_id] = (ev, benches)
        if any(k in low for k in INFERIOR_MARKERS):
            inferior[ev.paper_id] = (ev, benches)

    notes: list[ConflictNote] = []
    seen: set[tuple[str, str]] = set()
    for pid_a, (ev_a, bench_a) in superior.items():
        for pid_b, (ev_b, bench_b) in inferior.items():
            if pid_a == pid_b:
                continue
            shared = bench_a & bench_b
            if not shared:
                continue  # 没在聊同一件事，不算冲突
            key = tuple(sorted((pid_a, pid_b)))
            if key in seen:
                continue
            seen.add(key)
            notes.append(
                ConflictNote(
                    conflict_id=f"s{len(notes) + 1}",
                    kind="stance",
                    topic=f"{' / '.join(sorted(shared))} 上的表现",
                    detail=(
                        f"《{ev_a.paper_title or pid_a}》与《{ev_b.paper_title or pid_b}》"
                        f"在 {' / '.join(sorted(shared))} 上给出极性相反的结论，"
                        "请分别核对两者的实验设置后再下结论。"
                    ),
                    papers=[
                        ConflictPaper(pid_a, ev_a.paper_title, ev_a.page, ev_a.evidence_id),
                        ConflictPaper(pid_b, ev_b.paper_title, ev_b.page, ev_b.evidence_id),
                    ],
                )
            )
    return notes


def detect_conflicts(evidences) -> list[ConflictNote]:
    """入口：指标冲突 + 立场冲突。 evidences 需含 paper_id / paper_title / page / text。"""
    notes = _metric_conflicts(evidences) + _stance_conflicts(evidences)
    # 稳定编号，便于前端引用与测试断言
    for i, n in enumerate(notes, start=1):
        n.conflict_id = f"c{i}"
    return notes


def format_conflict_hint(notes: list[ConflictNote]) -> str:
    """把冲突信息注入生成 Prompt：要求模型显式说明分歧，不得融合成单一结论。"""
    if not notes:
        return ""
    lines = [
        "【证据冲突提示】检索到多篇论文在以下方面结论不一致。",
        "回答时必须显式指出分歧及可能原因（数据集/训练设置不同），",
        "不得把不同结论融合成单一结论，也不得替任何一方下断言：",
    ]
    for n in notes:
        lines.append(f"- [{n.kind}] {n.topic}：{n.detail}")
    return "\n".join(lines)


__all__ = [
    "ConflictNote",
    "ConflictPaper",
    "detect_conflicts",
    "format_conflict_hint",
    "METRIC_RE",
]
