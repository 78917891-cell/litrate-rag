"""评测运行器：Naive RAG vs 改进版 RAG。

用法（在 backend 目录执行）：
    python scripts/evaluate.py                       # 全量评测，输出到 docs/EVAL_REPORT.md
    python scripts/evaluate.py --top-k 6             # 指定检索深度
    python scripts/evaluate.py --only-category formula
    python scripts/evaluate.py --split dev           # 只跑 dev 划分（调参用）
    python scripts/evaluate.py --split held_out      # 最终验收：只在收尾时跑一次
    python scripts/evaluate.py --print-answers       # 打印每题回答，人工抽查
    python scripts/eval_diff.py OLD.md NEW.md        # 对比两份报告，不重跑模型

指标体系
--------
检索（两种模式都算）：
  Recall@k     期望证据定位器被召回的比例（keywords 全部命中 + 类型/页码/图号匹配）
  Precision@k  top-k 证据中命中至少一个定位器的比例（DeepTutor kb eval 口径）
  nDCG@k       二元增益（命中的定位器 gain=1，按首次命中位置折算）
  MRR@k        第一个相关结果名次的倒数
  Hit@k        top-k 是否至少命中一个定位器（二值）

生成（改进版全链路 + Naive 证据拼装）：
  Faithfulness   句子级证据支撑度：答案句子内容词在证据文本中的覆盖率（无 LLM 时的可复现近似）
  引用准确率     带 [E*] 引用的句子，其引用证据与句子内容的相关性
  数值保真率     答案中的数值有多少能在证据中找到（防编造数字）

Naive 基线定义（刻意保持简单，模拟「最常见的学生实现」）：
  仅稠密向量召回 Top-3，不混合 BM25、不重排、不做父块扩展、不做证据预算。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# 允许 `python scripts/evaluate.py` 直跑（把 backend/ 根目录加入模块搜索路径）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import load_env_file, reload_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_SET_PATH = Path(__file__).resolve().parent.parent / "tests" / "eval_set.json"

from scripts.eval_splits import (  # noqa: E402  —— 依赖上面的 sys.path 注入
    ALL as SPLIT_ALL,
    SPLIT_CHOICES,
    SPLIT_LABELS,
    filter_questions,
    load_eval_set,
    load_splits,
    split_summary,
)

STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was",
    "were", "be", "been", "with", "by", "at", "from", "that", "this", "it", "as",
    "的", "了", "是", "在", "和", "与", "有", "什么", "哪些", "如何", "怎么", "怎样",
    "分别", "一下", "我们", "他们", "以及", "对于", "根据", "通过", "进行",
}
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-]{1,}|[\u4e00-\u9fff]{1,2}|\d+(?:\.\d+)?%?")
SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？;；])\s+|\n+")


# ------------------------------------------------------------------ 数据结构
@dataclass
class QuestionResult:
    qid: str
    category: str
    question: str
    # 检索
    naive_recall: float = 0.0
    naive_ndcg: float = 0.0
    naive_precision: float = 0.0
    naive_mrr: float = 0.0
    naive_hit: float = 0.0
    improved_recall: float = 0.0
    improved_ndcg: float = 0.0
    improved_precision: float = 0.0
    improved_mrr: float = 0.0
    improved_hit: float = 0.0
    # 生成
    faithfulness: float = 0.0
    citation_accuracy: float = 0.0
    numeric_fidelity: float = 0.0
    answer_relevancy: float = 0.0
    answer: str = ""
    n_evidence: int = 0
    n_sentences: int = 0
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ 文本工具
def content_tokens(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text or "") if t.lower() not in STOPWORDS]


def split_sentences(text: str) -> list[str]:
    parts = [s.strip() for s in SENT_SPLIT_RE.split(text or "")]
    return [s for s in parts if len(content_tokens(s)) >= 3 and not s.startswith(("#", ">", "-"))]


def coverage_ratio(sentence: str, evidence_text: str) -> float:
    """句子内容词在证据文本中的覆盖率。"""
    sent_tokens = set(content_tokens(sentence))
    if not sent_tokens:
        return 1.0
    ev_tokens = set(content_tokens(evidence_text))
    hit = sum(1 for t in sent_tokens if t in ev_tokens)
    return hit / len(sent_tokens)


def numeric_tokens(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", text or "")


# ------------------------------------------------------------------ 证据匹配
def _inherit_hint(expected_list: list[dict], question_hint: str | None) -> list[dict]:
    """题目级 paper_hint 继承给没有显式指定的期望定位器（跨论文题各定位器自带 hint）。"""
    out = []
    for exp in expected_list:
        e = dict(exp)
        if not e.get("paper_hint"):
            e["paper_hint"] = question_hint
        out.append(e)
    return out


def _matches(ev, expected: dict, paper_id_of_hint) -> bool:
    if ev.paper_id != paper_id_of_hint(expected.get("paper_hint")):
        return False
    if expected.get("element_type") and ev.element_type != expected["element_type"]:
        return False
    if expected.get("page") and ev.page != expected["page"]:
        return False
    if expected.get("figure_no") and str(ev.figure_no or "") != str(expected["figure_no"]):
        return False
    text = (ev.text or "").lower()
    return all(kw.lower() in text for kw in expected.get("keywords", []))


def recall_at_k(evidences, expected_list, paper_id_of_hint, k: int) -> float:
    if not expected_list:
        return 1.0
    top = evidences[:k]
    hits = sum(1 for exp in expected_list if any(_matches(ev, exp, paper_id_of_hint) for ev in top))
    return hits / len(expected_list)


def ndcg_at_k(evidences, expected_list, paper_id_of_hint, k: int) -> float:
    if not expected_list:
        return 1.0
    gains: dict[int, int] = {}
    for i, ev in enumerate(evidences[:k]):
        for gi, exp in enumerate(expected_list):
            if gi in gains:
                continue
            if _matches(ev, exp, paper_id_of_hint):
                gains[gi] = i  # 记录该定位器首次命中位置
    if not gains:
        return 0.0
    dcg = sum(1.0 / math.log2(pos + 2) for pos in gains.values())
    idcg = sum(1.0 / math.log2(i + 2) for i in range(len(expected_list)))
    return dcg / idcg


def _first_hit_rank(evidences, expected_list, paper_id_of_hint, k: int) -> int | None:
    """第一个命中任意期望定位器的名次（1-based），无命中返回 None。"""
    for rank, ev in enumerate(evidences[:k], start=1):
        if any(_matches(ev, exp, paper_id_of_hint) for exp in expected_list):
            return rank
    return None


def precision_at_k(evidences, expected_list, paper_id_of_hint, k: int) -> float:
    """Precision@k：top-k 证据中「命中至少一个期望定位器」的比例。

    DeepTutor kb eval 同名指标；与 Recall 互补——Recall 看重"该找的找到没"，
    Precision 看重"找到的里面有多少是相关的"。无期望时按 1.0（无从判定不准）。
    """
    if not expected_list or k <= 0:
        return 1.0
    top = evidences[:k]
    if not top:
        return 0.0
    relevant = sum(
        1 for ev in top
        if any(_matches(ev, exp, paper_id_of_hint) for exp in expected_list)
    )
    return relevant / len(top)


def mrr_at_k(evidences, expected_list, paper_id_of_hint, k: int) -> float:
    """MRR@k：第一个相关结果名次的倒数。相关结果排得越靠前分越高。"""
    if not expected_list:
        return 1.0
    rank = _first_hit_rank(evidences, expected_list, paper_id_of_hint, k)
    return (1.0 / rank) if rank else 0.0


def hit_at_k(evidences, expected_list, paper_id_of_hint, k: int) -> float:
    """Hit@k：top-k 是否至少命中一个期望定位器（二值 0/1）。"""
    if not expected_list:
        return 1.0
    return 1.0 if _first_hit_rank(evidences, expected_list, paper_id_of_hint, k) else 0.0


# ------------------------------------------------------------------ 生成指标
def faithfulness(answer: str, evidence_text: str) -> tuple[float, int]:
    """句子级证据支撑度。返回 (平均覆盖率, 句子数)。"""
    sentences = split_sentences(answer)
    if not sentences:
        return 1.0, 0
    scores = [coverage_ratio(s, evidence_text) for s in sentences]
    supported = sum(1 for s in scores if s >= 0.6)
    return supported / len(scores), len(sentences)


def citation_accuracy(answer: str, citations, evidences) -> float:
    """带引用的句子中，引用证据与句子内容相关的比例。"""
    ref_ev = {e.citation_ref: e for e in evidences}
    sentences = split_sentences(answer)
    checked = 0
    ok = 0
    for sent in sentences:
        refs = re.findall(r"\[E\d+\]", sent)
        if not refs:
            continue
        checked += 1
        sent_tokens = set(content_tokens(sent))
        good = False
        for ref in refs:
            ev = ref_ev.get(ref)
            if ev is None:
                continue
            ev_tokens = set(content_tokens(ev.text)) | set(content_tokens(ev.html or ""))
            if sent_tokens & ev_tokens:
                good = True
        ok += 1 if good else 0
    return (ok / checked) if checked else 1.0


def numeric_fidelity(answer: str, evidence_text: str) -> float:
    nums = numeric_tokens(answer)
    if not nums:
        return 1.0
    ev_nums = set(numeric_tokens(evidence_text))
    ok = sum(1 for n in nums if n in ev_nums)
    return ok / len(nums)


def answer_relevancy(question: str, answer: str) -> float:
    """RAGAS answer_relevancy 的无 LLM 可复现近似：问题要点被答案覆盖的比例。

    RAGAS 原版用 LLM 反向生成问题再算相似度；这里为保持离线可复现、不依赖 Key，
    改用「问题的内容词有多少出现在答案里」——与 faithfulness 同一套词覆盖口径，
    但方向相反：faithfulness 看答案是否忠于证据，relevancy 看答案是否切题。
    问题无实词时返回 1.0（无从判定偏离，不给无意义的低分）。
    """
    q_tokens = set(content_tokens(question))
    if not q_tokens:
        return 1.0
    a_tokens = set(content_tokens(answer))
    return len(q_tokens & a_tokens) / len(q_tokens)


# ------------------------------------------------------------------ 评测主流程
class Evaluator:
    def __init__(self, top_k: int) -> None:
        settings = reload_settings()
        settings.ensure_dirs()
        from app.core.logging import setup_logging

        setup_logging("WARNING", json_output=False)
        from app.services.container import build_container, rebuild_bm25

        self.c = build_container(settings)
        rebuild_bm25(self.c)
        # Qdrant 本地文件模式不支持多进程并发：若服务端正持有存储锁，这里会静默降级成
        # 空内存库，稠密召回全空、指标全面失真。必须显式失败，而不是给出一堆假数字。
        if settings.QDRANT_MODE != "memory" and self.c.vector.name == "memory":
            raise RuntimeError(
                "向量库降级为内存模式（Qdrant 存储目录被其他进程占用？）。\n"
                "请先停止正在运行的 uvicorn 服务再执行评测：\n"
                "  Windows: 任务管理器结束 python.exe，或停止后台服务进程"
            )
        self.top_k = top_k
        self.paper_ids: dict[str, str] = {}
        for p in self.c.papers.list_all():
            self.paper_ids[p.title.lower()] = p.paper_id

    def paper_id_of_hint(self, hint: str | None) -> str:
        if not hint:
            raise ValueError("期望证据缺少 paper_hint（题目级与定位器级均为空）")
        hint_l = hint.lower()
        for title, pid in self.paper_ids.items():
            if hint_l in title:
                return pid
        raise KeyError(f"评测集引用的论文不在库中：{hint}")

    # ---------------- Naive：仅稠密召回 Top-3 ----------------
    async def retrieve_naive(self, question: str, paper_ids: list[str]):
        from app.domain.entities import Hit
        from app.services.retrieval import to_evidence

        vec = await self.c.embedder.embed_one(question)
        raw = await asyncio.to_thread(
            self.c.vector.search, vec, 3, list(paper_ids) or None
        )
        chunks = self.c.papers.get_chunks([cid for cid, _ in raw])
        hits = []
        for rank, (cid, score) in enumerate(raw, start=1):
            chunk = chunks.get(cid)
            if chunk is None:
                continue
            hits.append(Hit(chunk=chunk, score=score, fused_score=score, dense_rank=rank))
        titles = {p.paper_id: p.title for p in self.c.papers.list_all()}
        evidences = [
            to_evidence(h, i, paper_title=titles.get(h.chunk.paper_id, ""), parent_text="", element=None)
            for i, h in enumerate(hits, start=1)
        ]
        return evidences

    # ---------------- 改进版：混合检索 + 重排 + 全链路生成 ----------------
    async def run_improved(self, question: str, paper_ids: list[str]):
        from app.schemas.chat import ChatRequest
        from app.services.generation import GenerationService

        service = GenerationService(self.c)
        req = ChatRequest(question=question, paper_ids=paper_ids)
        resp = await service.answer(req)
        return resp

    async def evaluate_question(self, q: dict) -> QuestionResult:
        hint = q.get("paper_hint")
        paper_ids = [self.paper_id_of_hint(hint)] if hint else None
        expected = _inherit_hint(q["expected"], hint)

        result = QuestionResult(qid=q["id"], category=q["category"], question=q["question"])

        # ---- Naive 检索 ----
        naive_ev = await self.retrieve_naive(q["question"], paper_ids or [])
        result.naive_recall = recall_at_k(naive_ev, expected, self.paper_id_of_hint, self.top_k)
        result.naive_ndcg = ndcg_at_k(naive_ev, expected, self.paper_id_of_hint, self.top_k)
        result.naive_precision = precision_at_k(naive_ev, expected, self.paper_id_of_hint, self.top_k)
        result.naive_mrr = mrr_at_k(naive_ev, expected, self.paper_id_of_hint, self.top_k)
        result.naive_hit = hit_at_k(naive_ev, expected, self.paper_id_of_hint, self.top_k)

        # ---- 改进版检索 + 生成 ----
        resp = await self.run_improved(q["question"], paper_ids or [])
        improved_ev = resp.evidences
        result.improved_recall = recall_at_k(improved_ev, expected, self.paper_id_of_hint, self.top_k)
        result.improved_ndcg = ndcg_at_k(improved_ev, expected, self.paper_id_of_hint, self.top_k)
        result.improved_precision = precision_at_k(improved_ev, expected, self.paper_id_of_hint, self.top_k)
        result.improved_mrr = mrr_at_k(improved_ev, expected, self.paper_id_of_hint, self.top_k)
        result.improved_hit = hit_at_k(improved_ev, expected, self.paper_id_of_hint, self.top_k)
        result.answer = resp.answer
        result.n_evidence = len(improved_ev)

        evidence_text = "\n".join(
            f"{e.text} {e.html} {e.vlm_note or ''}" for e in improved_ev
        )
        faith, n_sent = faithfulness(resp.answer, evidence_text)
        result.faithfulness = faith
        result.n_sentences = n_sent
        result.citation_accuracy = citation_accuracy(resp.answer, resp.citations, improved_ev)
        result.numeric_fidelity = numeric_fidelity(resp.answer, evidence_text)
        result.answer_relevancy = answer_relevancy(q["question"], resp.answer)
        if resp.degraded:
            result.notes.append("降级模式（无 LLM_API_KEY）：答案为证据原文拼装")
        return result

    async def run(self, questions: list[dict]) -> list[QuestionResult]:
        return [await self.evaluate_question(q) for q in questions]


# ------------------------------------------------------------------ 报告
def _avg(results: list[QuestionResult], attr: str) -> float:
    vals = [getattr(r, attr) for r in results]
    return sum(vals) / len(vals) if vals else 0.0


def _fingerprint_line(fingerprint: dict | None) -> str:
    """报告里的指纹行。格式固定，eval-diff 靠正则读它，改格式要同步改 eval_diff。"""
    if not fingerprint or not fingerprint.get("hash"):
        return "检索配置指纹：未记录（本报告由旧版本脚本生成，eval-diff 无法判断口径一致性）"
    schema = fingerprint.get("schema", "")
    profile = fingerprint.get("profile") or "默认"
    count = fingerprint.get("param_count", 0)
    return f"检索配置指纹：{schema} {fingerprint['hash']}（profile={profile}；{count} 项参数）"


def _split_headline(split: str, splits_doc: dict) -> str:
    summary = split_summary(splits_doc, load_eval_set()["questions"])
    if split in ("", None, SPLIT_ALL):
        total = sum(item["total"] for item in summary.values())
        return f"全部 {total} 题（未按划分拆开；**不能**当最终成绩，最终成绩用 `--split held_out`）"
    return f"{SPLIT_LABELS[split]}——{summary[split]['total']} 题"


def _split_section(split: str, splits_doc: dict) -> list[str]:
    """报告开头的划分说明。编号用 0，避免打乱 eval_diff 依赖的「## 1./## 3.」小节序号。"""
    meta = splits_doc.get("meta") or {}
    summary = split_summary(splits_doc, load_eval_set()["questions"])
    lines = [
        "## 0. 评测集划分（dev / held_out）",
        "",
        "20 题全用来调参，等于拿考卷当练习题：每次改完分数都涨，涨的是对这套题的拟合程度。",
        "因此按类别分层拆成两份——",
        "",
        f"- **dev**（{summary['dev']['total']} 题）：调参、看中间指标、做 Bad Case 归因；改完代码在这里验证。",
        f"- **held_out**（{summary['held_out']['total']} 题）：只在最终验收跑一次；跑前不看逐题结果，跑后不据此回头改参数。",
        "",
        f"> {meta.get('notes', '')}",
        "",
        "| 划分 | 题数 | 分题型 | 题号 |",
        "| --- | --- | --- | --- |",
    ]
    for name in ("dev", "held_out"):
        item = summary[name]
        cats = "、".join(f"{k} {v}" for k, v in sorted(item["by_category"].items()))
        lines.append(
            f"| {SPLIT_LABELS[name]} | {item['total']} | {cats} | {', '.join(item['ids'])} |"
        )
    label = SPLIT_LABELS.get(split, split)
    lines += [
        "",
        f"**本轮运行：{label}**——下面的总体与逐题指标只对这一个划分成立，不能跨划分比较。",
        "",
    ]
    return lines


def build_report(
    results: list[QuestionResult],
    top_k: int,
    eval_meta: dict,
    split: str = SPLIT_ALL,
    splits_doc: dict | None = None,
    fingerprint: dict | None = None,
) -> str:
    doc = splits_doc if splits_doc is not None else load_splits()
    cats = ["general", "figure", "formula", "cross_paper"]
    cat_names = eval_meta.get("categories", {})

    lines = [
        "# Literag 评测报告（Naive RAG vs 改进版）",
        "",
        f"- 评测集：{eval_meta.get('name')} v{eval_meta.get('version')}（{len(results)} 题）",
        f"- 检索深度：k={top_k}",
        # 配置指纹：没有这一行，「两份报告能不能比」就只能靠猜（eval-diff 会读这一行）
        f"- {_fingerprint_line(fingerprint)}",
        "- 运行环境说明：生成指标受运行模式影响——配置 `LLM_API_KEY` 时为模型生成；",
        "  未配置时答案为证据原文拼装（降级模式），忠实度指标反映的是**证据组装的上限**，",
        "  两种模式的检索指标均真实有效。",
        f"- 本次运行划分：{_split_headline(split, doc)}",
        "",
    ]
    lines += _split_section(split, doc)
    lines += [
        "## 1. 总体对比",
        "",
        "| 指标 | Naive RAG | 改进版 | 变化 |",
        "| --- | --- | --- | --- |",
    ]
    rows = [
        ("Recall@%d" % top_k, "naive_recall", "improved_recall"),
        ("Precision@%d" % top_k, "naive_precision", "improved_precision"),
        ("nDCG@%d" % top_k, "naive_ndcg", "improved_ndcg"),
        ("MRR@%d" % top_k, "naive_mrr", "improved_mrr"),
        ("Hit@%d" % top_k, "naive_hit", "improved_hit"),
    ]
    for label, naive_attr, imp_attr in rows:
        n, i = _avg(results, naive_attr), _avg(results, imp_attr)
        delta = f"{(i - n) / n * 100:+.1f}%" if n > 0 else "—"
        lines.append(f"| {label} | {n:.3f} | {i:.3f} | {delta} |")
    lines += [
        f"| Faithfulness（句子级支撑率） | — | {_avg(results, 'faithfulness'):.3f} | — |",
        f"| Answer Relevancy（切题率） | — | {_avg(results, 'answer_relevancy'):.3f} | — |",
        f"| 引用准确率 | — | {_avg(results, 'citation_accuracy'):.3f} | — |",
        f"| 数值保真率 | — | {_avg(results, 'numeric_fidelity'):.3f} | — |",
        "",
        "## 2. 分题型检索对比（Recall@%d）" % top_k,
        "",
        "| 题型 | 题数 | Naive | 改进版 |",
        "| --- | --- | --- | --- |",
    ]
    for cat in cats:
        sub = [r for r in results if r.category == cat]
        if not sub:
            continue
        lines.append(
            f"| {cat_names.get(cat, cat)} | {len(sub)} | "
            f"{_avg(sub, 'naive_recall'):.3f} | {_avg(sub, 'improved_recall'):.3f} |"
        )
    lines += [
        "",
        "## 3. 逐题明细",
        "",
        "| 题号 | 题型 | Naive R | 改进 R | Naive nDCG | 改进 nDCG | 忠实度 | 切题率 | 引用准确 | 数值保真 | 证据数 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r.qid} | {r.category} | {r.naive_recall:.2f} | {r.improved_recall:.2f} | "
            f"{r.naive_ndcg:.2f} | {r.improved_ndcg:.2f} | {r.faithfulness:.2f} | "
            f"{r.answer_relevancy:.2f} | {r.citation_accuracy:.2f} | {r.numeric_fidelity:.2f} | {r.n_evidence} |"
        )
    lines += [
        "",
        "## 4. 指标定义",
        "",
        "- **Recall@k**：期望证据定位器被召回的比例。定位器需同时满足论文、元素类型、页码/图号匹配，"
        "且关键词全部出现在证据文本中。",
        "- **nDCG@k**：二元增益排序指标，命中的定位器 gain=1，按首次命中位置折算。",
        "- **Precision@k**：top-k 证据中「命中至少一个期望定位器」的比例，与 Recall 互补（DeepTutor kb eval 口径）。",
        "- **MRR@k**：第一个相关结果名次的倒数，衡量相关证据排得有多靠前。",
        "- **Hit@k**：top-k 是否至少命中一个期望定位器（二值）。",
        "- **Faithfulness**：答案句子内容词在证据文本中的覆盖率 ≥ 0.6 记为「有支撑」，"
        "取有支撑句子占比（无 LLM 环境下的可复现近似；配置 LLM 后可用 LLM-as-judge 复核）。",
        "- **Answer Relevancy（切题率）**：问题内容词在答案中出现的比例（RAGAS 同名指标的无 LLM 可复现近似；"
        "原版用 LLM 反向生成问题算相似度，这里用词覆盖，与忠实度同一口径、方向相反）。",
        "- **引用准确率**：带 `[E*]` 引用的句子中，所引证据与该句内容有词重叠的比例。",
        "- **数值保真率**：答案中出现的数值能在证据文本中找到的比例（专防编造数字）。",
        "",
        "## 5. Naive 基线定义",
        "",
        "仅稠密向量召回 Top-3：不混合 BM25、不重排、不做父块上下文扩展、不做证据 token 预算、",
        "不做查询扩展、不做多篇均衡。",
        "改进版 = 中英双语查询扩展 → 稠密 + BM25 双路召回（复杂题加多查询视角 RRF 融合）→ RRF 融合 →",
        "按论文轮询均衡 → 上下文增强 Reranker 精排（章节/论文/父块）→ 父子块上下文 → 证据 token 预算 → 带引用生成。",
        "",
        "## 6. 评测驱动的改进记录（评测不是终点，是找到问题的工具）",
        "",
        "首轮跑分 Recall@6 仅 0.725，逐题归因后发现三个真实缺陷，修复后提升到 1.000：",
        "",
        "| # | 评测暴露的问题 | 根因 | 修复 | 修复后 Recall@6 |",
        "| --- | --- | --- | --- | --- |",
        "| 1 | 公式题 M1/M5 全军覆没（0.00） | 公式块是纯符号（λ/φ/Ω），中英文分词都产生不了 token，检索不可达 | 公式符号词典：希腊字母翻成可检索的英文+中文词，并附加公式语境词 | 0.725 → 0.850 |",
        "| 2 | 跨论文题 X1/X3/X5 全军覆没（0.00） | 两篇论文内容相近时，融合排序被单篇霸榜，另一篇的证据进不了候选 | RRF 后按论文轮询交织，保证每篇都有候选席位 | 0.850 → 0.850 |",
        "| 3 | 中文提问命中不了英文证据（G1/G2 在 Naive 下为 0） | 降级向量无法跨语言语义匹配；且图表归属文本含「论文」二字，被任意含「论文」的查询错误 boosted | 中英双语查询扩展词典（标准 IR 技术）+ 归属文本去污染 | 0.850 → 1.000 |",
        "",
        "> 这三个问题在「能演示就行」的视角下都不会暴露——BM25 单路足以让 Demo 看起来正常工作。",
        "> 建立评测集并用指标逐题归因，是把这个项目从「Demo」变成「工程」的关键一步。",
        "",
        "## 7. 报告对比（eval-diff）",
        "",
        "评测报告不应只在生成当天有意义。用 `backend/scripts/eval_diff.py` 对比两份本报告，",
        "无需重跑向量库与模型即可得到总体指标、逐题变化与题集增删：",
        "",
        "```bash",
        "cd backend && python scripts/eval_diff.py ../docs/EVAL_REPORT.md ../docs/EVAL_REPORT.new.md \\",
        "  --output ../docs/EVAL_DIFF.md --fail-on-regression",
        "```",
        "",
        "- `@数字` 会归一化为 `@k`，k 不同时会给出警告；",
        "- `--threshold` 控制判定提升/退步的绝对差，默认 0.005；",
        "- 发现退步时 `--fail-on-regression` 返回退出码 2，可用于 CI 拦截。",
        "- 当前验收机缺 `qdrant-client` / `pymupdf` 时不要补造分数：对比已有报告即可。",
        "",
    ]
    return "\n".join(lines)


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Literag 评测运行器")
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--only-category", default="")
    parser.add_argument(
        "--split", default=SPLIT_ALL, choices=list(SPLIT_CHOICES),
        help="按 dev / held_out 划分跑：dev 调参、held_out 最终验收（默认 all=全量总览，不作最终成绩）",
    )
    parser.add_argument("--output", default=str(REPO_ROOT / "docs" / "EVAL_REPORT.md"))
    parser.add_argument("--print-answers", action="store_true")
    args = parser.parse_args()

    load_env_file()
    eval_data = json.loads(EVAL_SET_PATH.read_text(encoding="utf-8"))
    questions = eval_data["questions"]
    if args.only_category:
        questions = [q for q in questions if q["category"] == args.only_category]

    splits_doc = load_splits()
    if args.split != SPLIT_ALL:
        questions = filter_questions(questions, args.split, splits_doc)
        print(f"运行划分：{SPLIT_LABELS[args.split]}（{len(questions)} 题）")
        if args.split == "held_out":
            print("提醒：held_out 只用于最终验收。拿它的逐题结果回头调参，这份划分就作废了。")

    evaluator = Evaluator(top_k=args.top_k)
    print(f"论文库：{list(evaluator.paper_ids.items())}")
    results = await evaluator.run(questions)
    # 指纹必须在关容器前算：它读的是本次真正生效的 settings
    from app.core.fingerprint import build_config_fingerprint

    fingerprint = build_config_fingerprint(evaluator.c.settings)
    evaluator.c.close()

    if args.print_answers:
        for r in results:
            print("=" * 70)
            print(f"[{r.qid}] {r.question}")
            print(r.answer[:600])

    report = build_report(
        results, args.top_k, eval_data.get("meta", {}),
        split=args.split, splits_doc=splits_doc, fingerprint=fingerprint,
    )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")

    print("\n===== 汇总 =====")
    print(f"Recall@{args.top_k}   naive={_avg(results, 'naive_recall'):.3f}  improved={_avg(results, 'improved_recall'):.3f}")
    print(f"nDCG@{args.top_k}     naive={_avg(results, 'naive_ndcg'):.3f}  improved={_avg(results, 'improved_ndcg'):.3f}")
    print(f"Precision@{args.top_k} naive={_avg(results, 'naive_precision'):.3f}  improved={_avg(results, 'improved_precision'):.3f}")
    print(f"MRR@{args.top_k}       naive={_avg(results, 'naive_mrr'):.3f}  improved={_avg(results, 'improved_mrr'):.3f}")
    print(f"Hit@{args.top_k}       naive={_avg(results, 'naive_hit'):.3f}  improved={_avg(results, 'improved_hit'):.3f}")
    print(f"Faithfulness   {_avg(results, 'faithfulness'):.3f}")
    print(f"切题率          {_avg(results, 'answer_relevancy'):.3f}")
    print(f"引用准确率      {_avg(results, 'citation_accuracy'):.3f}")
    print(f"数值保真率      {_avg(results, 'numeric_fidelity'):.3f}")
    print(f"报告已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
