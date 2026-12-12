"""难负例挖掘（借鉴 RAGatouille 的 hard negative mining）。

RAGatouille 的 TrainingDataProcessor 会从检索结果里挑「和正例很难区分」的负例，
用来训练/诊断检索模型。本项目不做训练，但可以把这些难例**变成可复盘的证据**：
对 20 题评测集和近期 Bad Case 各跑一次检索，找出「排名比正例还高、却不满足
期望定位器」的块，导出 JSONL，并直接用失败诊断门诊的 P01–P12 模式标注。

用法（仓库任意目录）：
    python backend/scripts/mine_hard_negatives.py
    python backend/scripts/mine_hard_negatives.py --top-k 20 --feedback-limit 0 --out data/hard.jsonl

输出只写 data/（已 gitignore），不上传用户反馈原文。退出码 0 = 正常完成。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.config import load_env_file, reload_settings  # noqa: E402
from app.pipelines.failure_clinic import diagnose  # noqa: E402
from app.services.container import build_container, rebuild_bm25  # noqa: E402
from app.services.retrieval import RetrievalService  # noqa: E402

EVAL_SET = BACKEND / "tests" / "eval_set.json"


def hard_negative_indices(flags: list[bool], top_k: int) -> tuple[list[int], str]:
    """返回难负例下标：优先取排在正例之前的无关块；没有正例则取头部候选。"""
    if not flags:
        return [], "no_candidates"
    first_positive = next((i for i, yes in enumerate(flags) if yes), None)
    if first_positive is None:
        return list(range(min(top_k, len(flags)))), "no_positive_found"
    return [i for i in range(first_positive) if not flags[i]], "ranked_above_positive"


def _is_positive(chunk, expected: list[dict], title: str) -> bool:
    if chunk is None or not expected:
        return False
    text = (chunk.text or "").lower()
    for locator in expected:
        if locator.get("element_type") and locator["element_type"] != chunk.element_type.value:
            continue
        if locator.get("page") and int(locator["page"]) != chunk.page:
            continue
        if not all(str(kw).lower() in text for kw in locator.get("keywords", [])):
            continue
        hint = str(locator.get("paper_hint") or "")
        if hint and hint.lower() not in title.lower():
            continue
        return True
    return False


def _mine_one(question: str, expected: list[dict], paper_hint: str, source: str,
              question_id: str, feedback: dict, retrieval, papers, top_k: int) -> list[dict]:
    outcome = asyncio.run(retrieval.retrieve(question, top_k=top_k))
    if not outcome.candidates:
        return []
    # outcome.candidates 是 Hit 列表（完整 Chunk + 各路分数），不是轨迹快照
    titles: dict[str, str] = {}
    flags: list[bool] = []
    hint = paper_hint or (expected[0].get("paper_hint", "") if expected else "")
    for cand in outcome.candidates:
        chunk = cand.chunk
        pid = chunk.paper_id
        if pid not in titles:
            paper = papers.get(pid)
            titles[pid] = paper.title if paper and paper.title else pid
        flags.append(_is_positive(chunk, expected, titles[pid]) and
                     (not hint or hint.lower() in titles[pid].lower()))

    indices, reason = hard_negative_indices(flags, top_k)

    comment = str(feedback.get("comment") or "")
    if source == "eval":
        comment = "评测题的高排名候选不满足期望证据定位器"
    verdict = diagnose({
        "error_type": str(feedback.get("error_type") or ""),
        "comment": comment,
        "question": question,
    })

    out: list[dict] = []
    for i in indices:
        cand = outcome.candidates[i]
        chunk = cand.chunk
        pid = chunk.paper_id
        out.append({
            "question_id": question_id,
            "source": source,
            "question": question[:300],
            "chunk_id": chunk.chunk_id,
            "paper_id": pid,
            "paper_title": titles.get(pid, ""),
            "page": chunk.page,
            "element_type": chunk.element_type.value,
            "rank": i + 1,
            "fused_score": round(cand.fused_score, 6),
            "rerank_score": round(cand.rerank_score, 6),
            "maxsim_score": round(getattr(cand, "maxsim_score", 0.0), 6),
            "reason": reason,
            "clinic_pattern": verdict.primary,
            "clinic_fix": verdict.minimal_fix,
            "preview": chunk.text[:200],
        })
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="挖掘检索难负例（JSONL）")
    parser.add_argument("--top-k", type=int, default=10, help="每题考察的候选数")
    parser.add_argument("--feedback-limit", type=int, default=20, help="考察最近多少条差评；0 表示跳过")
    parser.add_argument("--out", default=str(REPO_ROOT / "data" / "hard_negatives.jsonl"))
    args = parser.parse_args(argv)

    load_env_file()
    settings = reload_settings()
    settings.ensure_dirs()
    from app.core.logging import setup_logging

    setup_logging(settings.LOG_LEVEL, json_output=False)
    c = build_container(settings)
    rebuild_bm25(c)
    retrieval = RetrievalService(c)

    tasks: list[tuple] = []
    eval_data = json.loads(EVAL_SET.read_text(encoding="utf-8"))
    for q in eval_data.get("questions", []):
        tasks.append((q["question"], q.get("expected", []), q.get("paper_hint", ""),
                      "eval", q.get("id", ""), {}))
    if args.feedback_limit > 0:
        for fb in c.feedback.list_recent(limit=args.feedback_limit, rating="down"):
            tasks.append((fb.get("question") or "", [], "", "feedback",
                          fb.get("feedback_id", ""), fb))

    rows: list[dict] = []
    for question, expected, hint, source, qid, feedback in tasks:
        if not question.strip():
            continue
        rows.extend(_mine_one(question, expected, hint, source, qid, feedback,
                              retrieval, c.papers, args.top_k))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"考察 {len(tasks)} 个问题，挖出 {len(rows)} 条难负例 -> {out}")
    for pattern, count in Counter(r["clinic_pattern"] for r in rows).most_common():
        print(f"  {pattern}: {count}")
    c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
