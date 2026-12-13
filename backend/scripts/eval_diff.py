"""评测报告对比工具（eval-diff）。

借鉴 DeepTutor 的 eval-diff 思路：评测的价值不只在一次跑分，而在于改代码前后
能否稳定对比。这里不重跑评测，只对比两份由 `scripts/evaluate.py` 生成的 Markdown
报告，避免为了看差异而再次依赖向量库/模型环境。

用法（在 backend 目录执行）：
    python scripts/eval_diff.py ../docs/EVAL_REPORT.md ../docs/EVAL_REPORT.new.md
    python scripts/eval_diff.py old.md new.md --output ../docs/EVAL_DIFF.md
    python scripts/eval_diff.py old.md new.md --threshold 0.01 --fail-on-regression

对比范围：
  - 总体指标：按 Naive / 改进版拆开，@数字 归一化为 @k（跨 k 只作趋势参考）
  - 逐题明细：只列出达到阈值的变化与新增/缺失题
  - 题集变化：新增题、缺失题
退出码：正常 0；`--fail-on-regression` 且发现退步时 2。
"""
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

NUMBER_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
AT_K_RE = re.compile(r"@\d+")
TOP_K_RE = re.compile(r"检索深度[：:]\s*k=(\d+)")
# 指纹行格式由 evaluate.py 的 `_fingerprint_line` 产出；旧报告没有这一行，解析为 None
FINGERPRINT_RE = re.compile(r"检索配置指纹[：:]\s*(\S+)\s+([0-9a-fA-F]{8,})")

# 逐题明细表列名兼容新旧报告：老报告没有「切题率」，新报告有。
QUESTION_COLUMNS: dict[str, tuple[str, ...]] = {
    "naive_recall": ("Naive R", "Naive Recall", "Naive Recall@k"),
    "improved_recall": ("改进 R", "改进版 R", "Improved R"),
    "naive_ndcg": ("Naive nDCG",),
    "improved_ndcg": ("改进 nDCG",),
    "faithfulness": ("忠实度",),
    "answer_relevancy": ("切题率",),
    "citation_accuracy": ("引用准确", "引用准确率"),
    "numeric_fidelity": ("数值保真", "数值保真率"),
    "n_evidence": ("证据数",),
}

KIND_LABEL = {
    "improve": "提升",
    "regress": "退步",
    "flat": "持平",
    "new": "新增",
    "removed": "缺失",
}


# ------------------------------------------------------------------ 数据结构
@dataclass
class QuestionRow:
    qid: str
    category: str
    metrics: dict[str, float]


@dataclass
class EvalReport:
    path: Path
    top_k: int | None
    overall: dict[tuple[str, str], float]
    questions: dict[str, QuestionRow]
    # 检索配置指纹（schema + hash）。旧报告没有这一行时为 None
    fingerprint: dict[str, str] | None = None

    @property
    def fingerprint_hash(self) -> str:
        return (self.fingerprint or {}).get("hash", "")


@dataclass(frozen=True)
class MetricChange:
    scope: str
    label: str
    before: float | None
    after: float | None
    context: str = ""

    @property
    def delta(self) -> float | None:
        if self.before is None or self.after is None:
            return None
        return self.after - self.before

    def kind(self, threshold: float) -> str:
        delta = self.delta
        if delta is None:
            return "new" if self.before is None else "removed"
        if delta > threshold:
            return "improve"
        if delta < -threshold:
            return "regress"
        return "flat"


@dataclass
class Comparison:
    overall: list[MetricChange]
    questions: list[MetricChange]
    new_questions: list[str]
    removed_questions: list[str]
    top_k_before: int | None
    top_k_after: int | None
    fingerprint_before: dict[str, str] | None = None
    fingerprint_after: dict[str, str] | None = None

    @property
    def fingerprint_verdict(self) -> str:
        """三态：same / differ / unknown。unknown 包含「两份都缺」与「只缺一份」。"""
        before = (self.fingerprint_before or {}).get("hash", "")
        after = (self.fingerprint_after or {}).get("hash", "")
        if not before or not after:
            return "unknown"
        return "same" if before == after else "differ"


# ------------------------------------------------------------------ Markdown 解析
def _section_lines(text: str, heading_prefix: str) -> list[str]:
    """取某个 `## ` 小节的内容行，不含标题本身与下一个 `## ` 标题。"""
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith("## ") and line[3:].strip().startswith(heading_prefix):
            out: list[str] = []
            for nxt in lines[idx + 1 :]:
                if nxt.startswith("## "):
                    break
                out.append(nxt)
            return out
    return []


def _table_rows(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if cells and all(cell and set(cell) <= set("-:") and "-" in cell for cell in cells):
            continue  # 分隔行 |---|---|
        rows.append(cells)
    return rows


def _number(cell: str) -> float | None:
    value = cell.strip()
    if not NUMBER_RE.fullmatch(value):
        return None
    return float(value)


def _normalized_metric(label: str) -> str:
    """把 Recall@6 / Recall@10 归一到 Recall@k；k 差异单独在报告里提示。"""
    return AT_K_RE.sub("@k", label.strip())


def parse_eval_report(path: str | Path) -> EvalReport:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")
    top_match = TOP_K_RE.search(text)
    top_k = int(top_match.group(1)) if top_match else None
    fp_match = FINGERPRINT_RE.search(text)
    fingerprint = (
        {"schema": fp_match.group(1), "hash": fp_match.group(2)} if fp_match else None
    )

    overall: dict[tuple[str, str], float] = {}
    overall_rows = _table_rows(_section_lines(text, "1."))
    for cells in overall_rows:
        if not cells or cells[0] in ("指标", "") or len(cells) < 3:
            continue
        metric = _normalized_metric(cells[0])
        naive = _number(cells[1])
        improved = _number(cells[2])
        if naive is not None:
            overall[("naive", metric)] = naive
        if improved is not None:
            overall[("improved", metric)] = improved

    questions: dict[str, QuestionRow] = {}
    question_rows = _table_rows(_section_lines(text, "3."))
    header: list[str] | None = None
    for cells in question_rows:
        if header is None:
            header = cells
            continue
        if not cells or not cells[0]:
            continue
        qid = cells[0]
        category = ""
        if "题型" in header:
            idx = header.index("题型")
            category = cells[idx] if idx < len(cells) else ""
        metrics: dict[str, float] = {}
        for key, aliases in QUESTION_COLUMNS.items():
            idx = next((header.index(a) for a in aliases if a in header), None)
            if idx is None or idx >= len(cells):
                continue
            value = _number(cells[idx])
            if value is not None:
                metrics[key] = value
        questions[qid] = QuestionRow(qid=qid, category=category, metrics=metrics)

    return EvalReport(
        path=file_path, top_k=top_k, overall=overall, questions=questions, fingerprint=fingerprint
    )


# ------------------------------------------------------------------ 对比
def _is_change(change: MetricChange, threshold: float) -> bool:
    delta = change.delta
    if delta is None:
        return True  # 新增/缺失必须显式提示
    return abs(delta) >= threshold


def compare_reports(
    before: EvalReport, after: EvalReport, threshold: float = 0.005
) -> Comparison:
    overall_keys = list(before.overall)
    overall_keys += [key for key in after.overall if key not in before.overall]
    overall = [
        MetricChange(
            scope="overall",
            label=f"{side}.{metric}",
            before=before.overall.get((side, metric)),
            after=after.overall.get((side, metric)),
        )
        for side, metric in overall_keys
    ]

    qids = list(before.questions)
    qids += [qid for qid in after.questions if qid not in before.questions]
    questions: list[MetricChange] = []
    for qid in qids:
        old = before.questions.get(qid)
        new = after.questions.get(qid)
        old_metrics = old.metrics if old else {}
        new_metrics = new.metrics if new else {}
        metric_keys = list(old_metrics)
        metric_keys += [key for key in new_metrics if key not in old_metrics]
        category = new.category if new and new.category else (old.category if old else "")
        for metric in metric_keys:
            change = MetricChange(
                scope=qid,
                label=metric,
                before=old_metrics.get(metric),
                after=new_metrics.get(metric),
                context=category,
            )
            if _is_change(change, threshold):
                questions.append(change)

    new_questions = [qid for qid in after.questions if qid not in before.questions]
    removed_questions = [qid for qid in before.questions if qid not in after.questions]
    return Comparison(
        overall=overall,
        questions=questions,
        new_questions=new_questions,
        removed_questions=removed_questions,
        top_k_before=before.top_k,
        top_k_after=after.top_k,
        fingerprint_before=before.fingerprint,
        fingerprint_after=after.fingerprint,
    )


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def _fmt_delta(change: MetricChange, threshold: float) -> str:
    delta = change.delta
    if delta is None:
        return "新增" if change.before is None else "缺失"
    sign = "+" if delta > 0 else ""
    return f"{sign}{delta:.3f}"


def _count_by_kind(changes: list[MetricChange], threshold: float) -> dict[str, int]:
    counts = {kind: 0 for kind in KIND_LABEL}
    for change in changes:
        counts[change.kind(threshold)] += 1
    return counts


def build_diff_report(
    before: EvalReport, after: EvalReport, comparison: Comparison, threshold: float
) -> str:
    overall_counts = _count_by_kind(comparison.overall, threshold)
    question_counts = _count_by_kind(comparison.questions, threshold)
    top_k_before = comparison.top_k_before if comparison.top_k_before is not None else "未知"
    top_k_after = comparison.top_k_after if comparison.top_k_after is not None else "未知"

    lines = [
        "# Literag 评测报告对比（eval-diff）",
        "",
        f"- 基线：`{before.path}`",
        f"- 对照：`{after.path}`",
        f"- 变化阈值：绝对差 ≥ {threshold:.3f} 才计入提升/退步",
        f"- 检索深度：k={top_k_before} → k={top_k_after}",
    ]
    if comparison.top_k_before != comparison.top_k_after:
        lines.append("- 警告：两次评测的 k 不同；指标名已归一化为 @k，但绝对数值不完全可比。")
    # 口径检查放在最前：两份报告用的根本不是一套检索参数时，后面每个数字的差异都不可信
    verdict = comparison.fingerprint_verdict
    fp_before = (comparison.fingerprint_before or {}).get("hash", "")
    fp_after = (comparison.fingerprint_after or {}).get("hash", "")
    if verdict == "same":
        lines.append(f"- 检索配置指纹：一致（{fp_before}），两份报告同一口径，Δ 可直接采信。")
    elif verdict == "differ":
        lines.append(
            f"- **警告：检索配置指纹不同（{fp_before} → {fp_after}）**；"
            "下面的 Δ 里混着「参数变了」与「代码变了」两种原因，不可直接当作能力提升/退步。"
        )
    else:
        lines.append(
            "- 注意：报告缺少检索配置指纹（旧版脚本生成或手工编辑过），"
            "无法判断两次运行是否同一口径；Δ 仅作参考。"
        )

    lines += [
        "",
        "## 1. 总体指标",
        "",
        "| 口径 | 指标 | 基线 | 对照 | 变化 | 判定 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for change in comparison.overall:
        relative = ""
        if change.before not in (None, 0.0) and change.after is not None:
            ratio = change.delta / abs(change.before) * 100
            relative = f"（{ratio:+.1f}%）"
        lines.append(
            f"| {change.scope} | {change.label} | {_fmt(change.before)} | "
            f"{_fmt(change.after)} | {_fmt_delta(change, threshold)}{relative} | "
            f"{KIND_LABEL[change.kind(threshold)]} |"
        )

    lines += [
        "",
        "## 2. 逐题变化",
        "",
    ]
    if comparison.questions:
        lines += [
            "| 题号 | 题型 | 指标 | 基线 | 对照 | 变化 | 判定 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for change in comparison.questions:
            lines.append(
                f"| {change.scope} | {change.context or '—'} | {change.label} | "
                f"{_fmt(change.before)} | {_fmt(change.after)} | "
                f"{_fmt_delta(change, threshold)} | {KIND_LABEL[change.kind(threshold)]} |"
            )
    else:
        lines.append(f"无达到阈值 {threshold:.3f} 的逐题变化。")

    lines += [
        "",
        "## 3. 题集变化",
        "",
        f"- 新增题：{', '.join(comparison.new_questions) if comparison.new_questions else '无'}",
        f"- 缺失题：{', '.join(comparison.removed_questions) if comparison.removed_questions else '无'}",
        "",
        "## 4. 结论",
        "",
        "- 总体指标：提升 {improve} 项，退步 {regress} 项，持平 {flat} 项，新增 {new} 项，缺失 {removed} 项。".format(
            **overall_counts
        ),
        "- 逐题指标：提升 {improve} 项，退步 {regress} 项，持平 {flat} 项，新增 {new} 项，缺失 {removed} 项。".format(
            **question_counts
        ),
        "- 退步项应优先归因：检索看 Recall/MRR 是否下降，生成看忠实度/切题率是否下降。",
    ]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ CLI
def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="对比两份 Literag 评测报告")
    parser.add_argument("baseline", help="基线报告路径（旧）")
    parser.add_argument("current", help="对照报告路径（新）")
    parser.add_argument("--output", help="把差异报告写入文件；不传则打印到标准输出")
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.005,
        help="判定提升/退步的绝对差阈值，默认 0.005",
    )
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="发现退步时返回退出码 2，便于 CI 拦截",
    )
    args = parser.parse_args(argv)
    if args.threshold < 0:
        parser.error("--threshold 不能为负数")

    before = parse_eval_report(args.baseline)
    after = parse_eval_report(args.current)
    comparison = compare_reports(before, after, args.threshold)
    report = build_diff_report(before, after, comparison, args.threshold)

    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"差异报告已写入 {out}")
    else:
        print(report)

    if args.fail_on_regression:
        regressions = (
            _count_by_kind(comparison.overall, args.threshold)["regress"]
            + _count_by_kind(comparison.questions, args.threshold)["regress"]
        )
        if regressions:
            print(f"检测到 {regressions} 项退步")
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
