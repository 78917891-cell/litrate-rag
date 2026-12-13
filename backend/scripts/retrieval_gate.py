"""检索质量门禁（借鉴 ragvia 的 Evidence Retrieval Gate）。

**要解决的真问题**：生成指标（忠实度、引用准确率）跑一次要调 LLM，慢且不稳；而「检索到底
有没有把对的证据找回来」这件事，纯检索就能测、能复现、能进 CI。以前只有人肉跑完整评测才
发现召回掉了 8 个点，那时已经改了半个月代码。

与 `evaluate.py` 的分工很明确：
- `evaluate.py`：全链路评测，要生成答案，出人看的 Markdown 报告；
- `retrieval_gate.py`：**只跑检索**，不生成、不调模型，出机器看的 PASS/FAIL + 退出码，阈值化。

用法（在 backend 目录执行）：
    python scripts/retrieval_gate.py                       # 全量，按阈值判定
    python scripts/retrieval_gate.py --split dev           # 只跑 dev 划分（调参时用）
    python scripts/retrieval_gate.py --split held_out      # 最终验收
    python scripts/retrieval_gate.py --baseline ../docs/RETRIEVAL_BASELINE.json   # 与基线比，防回归
    python scripts/retrieval_gate.py --write-baseline ../docs/RETRIEVAL_BASELINE.json
    python scripts/retrieval_gate.py --json ../data/retrieval_gate.json

三条口径（写在前面，避免以后自己骗自己）：
1. **阈值按划分分开设**：dev 与 held_out 题不同，用同一套阈值等于给 held_out 放水或误杀；
2. **指标只对「同一套检索配置」可比**：报告里带配置指纹，指纹不同时基线对比会明确标
   `comparable=false`，此时 Δ 只作参考，不作为判定依据；
3. **弃答率是上界指标**：它涨了说明检索在「查不到」的边缘，判定用 `max_` 前缀，越小越好。

退出码：0 = 全部阈值通过；1 = 有指标不达标或基线回归；2 = 环境/数据问题（没库、划分错）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import load_env_file  # noqa: E402

GATE_SCHEMA = "literag.retrieval_gate.v1"
BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_THRESHOLDS = BACKEND_ROOT / "tests" / "retrieval_thresholds.json"

# 越小越好的指标：判定用与下界相反的符号
UPPER_BOUND_KEYS = ("max_abstain_rate",)
LOWER_BOUND_KEYS = (
    "retrieval_recall",
    "hit_at_k",
    "mrr_at_k",
    "ndcg_at_k",
    "precision_at_k",
)
ALL_KEYS = (*LOWER_BOUND_KEYS, *UPPER_BOUND_KEYS)

# 基线对比容差：比基线掉超过这个幅度就算回归（指标本身有噪声，不给零容差）
DEFAULT_TOLERANCE = 0.02


# ------------------------------------------------------------------ 阈值
def load_thresholds(path: str | Path, split: str) -> dict:
    """读阈值文件，返回 `default` 与本划分的合并结果（划分项覆盖默认项）。"""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"阈值文件不存在：{target}")
    doc = json.loads(target.read_text(encoding="utf-8"))
    base = dict(doc.get("default") or {})
    override = dict((doc.get("splits") or {}).get(split) or {})
    merged = {**base, **override}
    unknown = set(merged) - set(ALL_KEYS)
    if unknown:
        # 阈值写错名字是最危险的静默失败：门禁照报 PASS，其实一条都没检查
        raise ValueError(f"阈值文件含未知指标：{', '.join(sorted(unknown))}；可用：{', '.join(ALL_KEYS)}")
    return merged


def check_metrics(metrics: dict, thresholds: dict) -> list[dict]:
    """逐项判定。返回 [{key, actual, threshold, ok, kind}]，顺序固定、便于逐行对照。

    上界指标在阈值文件里写作 `max_xxx`（`max_abstain_rate`），实测值取自 `xxx`——
    名字里带 max_ 是为了让「越小越好」这件事在配置文件里自解释，不用查文档。
    """
    rows: list[dict] = []
    for key in ALL_KEYS:
        if key not in thresholds:
            continue
        source = key[len("max_"):] if key.startswith("max_") else key
        actual = float(metrics.get(source, 0.0))
        limit = float(thresholds[key])
        ok = actual <= limit if key in UPPER_BOUND_KEYS else actual >= limit
        rows.append({
            "key": key,
            "actual": round(actual, 4),
            "threshold": limit,
            "ok": ok,
            "kind": "max" if key in UPPER_BOUND_KEYS else "min",
        })
    return rows


def compare_baseline(metrics: dict, baseline: dict, tolerance: float = DEFAULT_TOLERANCE) -> dict:
    """与基线对比。只看下界指标的下降与上界指标的上涨。

    `worse` 统一成「变差了多少」（正数=变差），两类指标方向相反，别写反：
    下界指标变差是 now 比 before 小，上界指标变差是 now 比 before 大。
    """
    base_metrics = (baseline or {}).get("metrics") or {}
    drops: list[dict] = []
    for key in ALL_KEYS:
        source = key[len("max_"):] if key.startswith("max_") else key
        if source not in base_metrics:
            continue
        before = float(base_metrics[source])
        now = float(metrics.get(source, 0.0))
        worse = (before - now) if key in LOWER_BOUND_KEYS else (now - before)
        if worse > tolerance + 1e-9:
            drops.append({
                "key": source,
                "before": round(before, 4),
                "now": round(now, 4),
                "delta": round(now - before, 4),
                "tolerance": tolerance,
            })
    return {"tolerance": tolerance, "regressions": drops, "ok": not drops}


def fingerprint_of_container(container) -> dict:
    from app.core.fingerprint import build_config_fingerprint

    return build_config_fingerprint(container.settings)


def _comparable(a: dict, b: dict) -> tuple[bool, str]:
    """两份结果的检索配置指纹是否一致；不一致时给出人话理由。"""
    ha, hb = (a or {}).get("hash", ""), (b or {}).get("hash", "")
    if not ha or not hb:
        return False, "缺少配置指纹，无法判断两次运行是否同一口径"
    if ha == hb:
        return True, f"配置指纹一致（{ha[:12]}）"
    from app.core.fingerprint import diff_fingerprints

    diff = diff_fingerprints(a, b)
    names = "、".join(sorted(diff.get("changes") or {}))
    return False, f"配置指纹不同（{ha[:12]} → {hb[:12]}）：{names or '见 effective_config'}"


# ------------------------------------------------------------------ 跑检索
async def evaluate(questions: list[dict], *, top_k: int) -> dict:
    """逐题只跑检索，算 retrieval-only 指标。不生成、不调 LLM/VLM。"""
    from app.services.retrieval import RetrievalService, _needs_adaptive_recall, to_evidence
    from scripts.evaluate import (
        Evaluator,
        _inherit_hint,
        hit_at_k,
        mrr_at_k,
        ndcg_at_k,
        precision_at_k,
        recall_at_k,
    )

    evaluator = Evaluator(top_k)  # 复用它的容器构建与 paper_hint 解析（含向量库降级检查）
    container = evaluator.c
    retrieval = RetrievalService(container)
    titles = {p.paper_id: p.title for p in container.papers.list_all()}

    rows: list[dict] = []
    for q in questions:
        hint = q.get("paper_hint")
        paper_ids = [evaluator.paper_id_of_hint(hint)] if hint else None
        expected = _inherit_hint(q["expected"], hint)
        outcome = await retrieval.retrieve(q["question"], paper_ids=paper_ids, top_k=top_k)
        hits = outcome.hits[:top_k]
        evidences = [
            to_evidence(hit, i, paper_title=titles.get(hit.chunk.paper_id, ""))
            for i, hit in enumerate(hits, start=1)
        ]
        low_confidence, reason = _needs_adaptive_recall(hits, top_k)
        rows.append({
            "qid": q["id"],
            "category": q.get("category", ""),
            "question": q["question"],
            "n_evidence": len(evidences),
            "retrieval_recall": round(recall_at_k(evidences, expected, evaluator.paper_id_of_hint, top_k), 4),
            "precision_at_k": round(precision_at_k(evidences, expected, evaluator.paper_id_of_hint, top_k), 4),
            "hit_at_k": round(hit_at_k(evidences, expected, evaluator.paper_id_of_hint, top_k), 4),
            "mrr_at_k": round(mrr_at_k(evidences, expected, evaluator.paper_id_of_hint, top_k), 4),
            "ndcg_at_k": round(ndcg_at_k(evidences, expected, evaluator.paper_id_of_hint, top_k), 4),
            "abstained": not evidences,
            "low_confidence": bool(low_confidence),
            "low_confidence_reason": reason,
        })

    metrics = {
        key: round(sum(r[key] for r in rows) / len(rows), 4) if rows else 0.0
        for key in LOWER_BOUND_KEYS
    }
    metrics["abstain_rate"] = round(sum(1 for r in rows if r["abstained"]) / len(rows), 4) if rows else 0.0
    # 低置信率只报不判：它反映的是「检索在边缘晃」的程度，阈值化容易误杀（stub 环境尤其）
    info = {
        "low_confidence_rate": round(sum(1 for r in rows if r["low_confidence"]) / len(rows), 4) if rows else 0.0,
        "avg_evidence": round(sum(r["n_evidence"] for r in rows) / len(rows), 2) if rows else 0.0,
    }

    by_category: dict[str, dict] = {}
    for r in rows:
        bucket = by_category.setdefault(r["category"], {"n": 0, "retrieval_recall": 0.0, "hit_at_k": 0.0})
        bucket["n"] += 1
        bucket["retrieval_recall"] += r["retrieval_recall"]
        bucket["hit_at_k"] += r["hit_at_k"]
    for bucket in by_category.values():
        bucket["retrieval_recall"] = round(bucket["retrieval_recall"] / bucket["n"], 4)
        bucket["hit_at_k"] = round(bucket["hit_at_k"] / bucket["n"], 4)

    result = {
        "schema": GATE_SCHEMA,
        "top_k": top_k,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "questions": len(rows),
        "metrics": metrics,
        "info": info,
        "by_category": by_category,
        "items": rows,
        "config_fingerprint": fingerprint_of_container(container),
    }
    container.close()
    return result


# ------------------------------------------------------------------ 打印
def format_report(result: dict, checks: list[dict], baseline_report: dict | None, split: str) -> list[str]:
    m = result["metrics"]
    lines = [
        f"=== 检索质量门禁（{GATE_SCHEMA}）===",
        f"  划分 {split}｜{result['questions']} 题｜k={result['top_k']}"
        f"｜配置指纹 {result['config_fingerprint'].get('hash', '')[:12]}",
        "",
        f"  {'指标':18s} {'实测':>8s} {'阈值':>8s}   判定",
    ]
    for row in checks:
        mark = "PASS" if row["ok"] else "FAIL"
        op = "<=" if row["kind"] == "max" else ">="
        lines.append(
            f"  {row['key']:18s} {row['actual']:>8.4f} {op}{row['threshold']:<7.4f} [{mark}]"
        )
    skipped = [k for k in LOWER_BOUND_KEYS if k == "precision_at_k" and k not in {r["key"] for r in checks}]
    if skipped:
        lines.append(f"  （未设阈值、只报数：{', '.join(skipped)}）")

    info = result["info"]
    lines += [
        "",
        f"  参考（不判定）：低置信率 {info['low_confidence_rate']:.2%}"
        f"｜平均证据 {info['avg_evidence']} 条",
        "  分题型：",
    ]
    for cat, bucket in sorted(result["by_category"].items()):
        lines.append(
            f"    {cat:12s} n={bucket['n']:<2d} recall {bucket['retrieval_recall']:.4f}"
            f"｜hit@k {bucket['hit_at_k']:.4f}"
        )

    if baseline_report is not None:
        cmp = baseline_report["compare"]
        head = "可比" if baseline_report["comparable"] else "不可比"
        lines += ["", f"  基线对比（{head}）：{baseline_report['reason']}"]
        if cmp["regressions"]:
            for item in cmp["regressions"]:
                lines.append(
                    f"    ! {item['key']} {item['before']:.4f} → {item['now']:.4f}"
                    f"（Δ{item['delta']:+.4f}，容差 {item['tolerance']}）"
                )
            if not baseline_report["comparable"]:
                lines.append("    以上差异可能来自配置变更而非代码退化，不作为判定依据")
        else:
            lines.append(f"    无回归（容差 {cmp['tolerance']}）")
    return lines


# ------------------------------------------------------------------ 入口
def _write_json(path: str | Path, doc: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


async def _main(args) -> int:
    from scripts.eval_splits import SPLIT_CHOICES, filter_questions, load_eval_set, load_splits

    if args.split not in SPLIT_CHOICES:
        print(f"未知划分：{args.split}；可选：{', '.join(SPLIT_CHOICES)}")
        return 2
    doc = load_eval_set()
    questions = filter_questions(doc["questions"], args.split, load_splits())
    if not questions:
        print("筛完没有题目可跑，检查 --split 与评测集")
        return 2
    try:
        thresholds = load_thresholds(args.thresholds, args.split)
    except (FileNotFoundError, ValueError) as exc:
        print(f"阈值配置有问题：{exc}")
        return 2

    result = await evaluate(questions, top_k=args.top_k)
    checks = check_metrics(result["metrics"], thresholds)
    result["split"] = args.split
    result["thresholds"] = thresholds
    result["checks"] = checks

    baseline = None
    if args.baseline:
        path = Path(args.baseline)
        if not path.exists():
            print(f"基线文件不存在：{path}（先跑 --write-baseline 生成）")
            return 2
        base_doc = json.loads(path.read_text(encoding="utf-8"))
        comparable, reason = _comparable(base_doc.get("config_fingerprint") or {}, result["config_fingerprint"])
        cmp = compare_baseline(result["metrics"], base_doc, tolerance=args.tolerance)
        baseline = {"compare": cmp, "comparable": comparable, "reason": reason}
        result["baseline"] = baseline

    for line in format_report(result, checks, baseline, args.split):
        print(line)

    if args.json:
        _write_json(args.json, result)
        print(f"\n机器可读结果已写入 {args.json}")
    if args.write_baseline:
        base_doc = {
            "schema": GATE_SCHEMA,
            "split": args.split,
            "top_k": result["top_k"],
            "generated_at": result["generated_at"],
            "metrics": result["metrics"],
            "info": result["info"],
            "questions": result["questions"],
            "config_fingerprint": result["config_fingerprint"],
            "notes": "门禁基线：检索-only 指标，用于 CI 防回归。改动检索参数后需重新生成并复审。",
        }
        _write_json(args.write_baseline, base_doc)
        print(f"\n基线已写入 {args.write_baseline}")

    failed = [row for row in checks if not row["ok"]]
    regression = bool(baseline and not baseline["compare"]["ok"] and baseline["comparable"])
    if failed:
        print(f"\n判定：FAIL —— {len(failed)} 项不达标（{', '.join(r['key'] for r in failed)}）")
    elif regression:
        print("\n判定：FAIL —— 与基线相比出现回归")
    else:
        print("\n判定：PASS")
    return 0 if (not failed and not regression) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检索质量门禁（retrieval-only，不生成答案）")
    parser.add_argument("--split", default="all", help="dev / held_out / all（默认 all）")
    parser.add_argument("--top-k", type=int, default=None, help="检索深度 k（默认取 RERANK_TOP_K）")
    parser.add_argument("--thresholds", default=str(DEFAULT_THRESHOLDS), help="阈值 JSON 路径")
    parser.add_argument("--baseline", default="", help="与基线 JSON 对比，检测回归")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE, help="基线对比容差")
    parser.add_argument("--write-baseline", default="", help="把本次结果写成基线 JSON")
    parser.add_argument("--json", default="", help="把完整结果写成 JSON")
    args = parser.parse_args(argv)

    load_env_file()
    if args.top_k is None:
        from app.core.config import reload_settings

        args.top_k = reload_settings().RERANK_TOP_K
    return asyncio.run(_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
