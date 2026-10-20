"""多篇论文横向对比：创新点 / 方法 / 数据集 / 指标 表格。"""
from __future__ import annotations

import json
import re
import time

from app.core.logging import get_logger
from app.pipelines.prompts import PROMPT_VERSION, build_compare_messages
from app.schemas.chat import COMPARE_DIMENSIONS, CompareRequest, CompareResponse, PaperCard
from app.services.container import Container
from app.services.retrieval import RetrievalService

logger = get_logger(__name__)

COMPARE_QUERY = "创新点 方法 数据集 指标 实验结果 contribution method dataset metric"
# 注意：指标名与数值之间只允许出现冒号/等号/空白/中文冒号等"紧邻"分隔符。
# 早期用了 [^0-9]{0,12}，会把"mIoU 48.7, AP 42.5"里的逗号也吃进去，
# 导致 AP 被错配成 48.7 —— 指标差值算出来全是 0%，属于会误导读者的硬伤。
METRIC_RE = re.compile(
    r"(mIoU|mAP|AP50|AP|Top-1|Top-5|Accuracy|Acc|F1|PSNR|SSIM|BLEU|AUROC|AUC|IoU|FID|IS)"
    r"[\s:：=≈]{0,4}(\d{1,3}(?:\.\d{1,2})?)\s*%?",
    re.I,
)
# 从论文表格/摘要里正则抽取统一维度（降级模式下也能给出，不依赖 LLM）
PARAMS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[MB]\b", re.I)
FLOPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:G|M)?\s*FLOPs?", re.I)
BACKBONE_RE = re.compile(r"\b(ResNet|Swin-B|Swin-L|Swin-T|ViT-B|ViT-L|ConvNeXt|MobileNet|EfficientNet|DenseNet|VGG|DeiT)\b", re.I)
RES_RE = re.compile(r"\b(\d{3,4}\s*[×x]\s*\d{3,4})\b")
TRAIN_RE = re.compile(r"(SGD|AdamW|Adam|momentum|cosine|step|poly|lr\s*=\s*[\d.]+|batch\s*size\s*=\s*\d+)", re.I)


class ComparisonService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.retrieval = RetrievalService(container)

    async def compare_csv(self, req: CompareRequest) -> str:
        """导出对比表 CSV：先跑完整对比，再序列化为 CSV 字符串。"""
        resp = await self.compare(req)
        return self.to_csv(resp)

    async def compare(self, req: CompareRequest) -> CompareResponse:
        started = time.perf_counter()
        materials: list[str] = []
        base_cards: list[PaperCard] = []

        for paper_id in req.paper_ids:
            paper = self.c.papers.get_or_raise(paper_id)
            outcome = await self.retrieval.retrieve(COMPARE_QUERY, [paper_id], top_k=6)
            snippets = "\n".join(f"- {h.chunk.text[:500]}" for h in outcome.hits)
            materials.append(
                f"### 论文 {paper_id}\n标题：{paper.title}\n摘要：{paper.abstract[:800]}\n"
                f"关键片段：\n{snippets}"
            )
            card = PaperCard(
                paper_id=paper_id,
                title=paper.title,
                authors=paper.authors,
                year=paper.year,
                venue=paper.venue,
            )
            # 从论文表格/摘要正则抽取统一维度（降级模式也能给出，不依赖 LLM）
            for k, v in self._extract_fields(snippets).items():
                setattr(card, k, v)
            base_cards.append(card)

        degraded = self.c.llm.is_stub
        if degraded:
            cards = self._stub_cards(base_cards, materials)
            summary = "未配置 LLM_API_KEY，以下为从论文表格与摘要中正则提取的指标，非模型归纳。"
        else:
            msgs = build_compare_messages(materials)
            result = await self.c.llm.chat(msgs, temperature=0.1, max_tokens=2400, json_mode=True)
            self.c.devlog.record(
                "compare",
                provider=result.provider,
                model=result.model,
                messages=[m.to_log() for m in msgs],
                output=result.text,
                elapsed_ms=result.elapsed_ms,
                tags=["online", "compare", PROMPT_VERSION],
            )
            cards = self._merge_cards(base_cards, _parse_cards(result.text))
            summary = _parse_summary(result.text)

        columns = ["对比维度"] + [c.title or c.paper_id for c in cards]
        getters = {
            "核心创新点": lambda c: c.innovation,
            "方法要点": lambda c: c.method,
            "骨干网络": lambda c: c.backbone,
            "输入分辨率": lambda c: c.resolution,
            "参数量": lambda c: c.params,
            "FLOPs": lambda c: c.flops,
            "数据集": lambda c: c.dataset,
            "主要指标": lambda c: c.metrics,
            "训练策略": lambda c: c.train_strategy,
            "局限性": lambda c: c.limitations,
        }
        rows: list[dict[str, str]] = []
        row_sources: dict[str, dict[str, str]] = {}
        for dim in COMPARE_DIMENSIONS:
            getter = getters.get(dim)
            if getter is None:
                continue
            row = {"对比维度": dim}
            src_row: dict[str, str] = {}
            for card in cards:
                val = getter(card) or ""
                row[card.title or card.paper_id] = val
                src_row[card.title or card.paper_id] = self._source_of(dim, val, degraded)
            rows.append(row)
            row_sources[dim] = src_row

        metric_notes = self._metric_notes(cards)

        logger.info(
            "compare_done",
            extra={"extra_fields": {
                "papers": len(req.paper_ids),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }},
        )
        return CompareResponse(
            columns=columns,
            rows=rows,
            row_sources=row_sources,
            metric_notes=metric_notes,
            cards=cards,
            summary=summary,
            degraded=degraded,
        )

    # ------------------------------------------------------------------ 维度抽取与导出
    @staticmethod
    def _extract_fields(text: str) -> dict[str, str]:
        """从论文片段正则抽取统一对比维度；抽不到留空（宁缺毋滥，不编造）。"""
        out: dict[str, str] = {}
        m = BACKBONE_RE.search(text)
        if m:
            out["backbone"] = m.group(1)
        nums = PARAMS_RE.findall(text)
        if nums:
            # 取首个参数量（多为 Backbone 参数量），去重
            seen = sorted({n for n in nums}, key=lambda x: float(x), reverse=True)
            out["params"] = f"{seen[0]}M" if seen[0].replace('.', '', 1).isdigit() else f"{seen[0]}M"
        f = FLOPS_RE.search(text)
        if f:
            out["flops"] = f.group(0)
        r = RES_RE.search(text)
        if r:
            out["resolution"] = r.group(1).replace("x", "×")
        t = TRAIN_RE.findall(text)
        if t:
            out["train_strategy"] = "、".join(dict.fromkeys(t))[:120]
        return out

    @staticmethod
    def _source_of(dim: str, value: str, degraded: bool) -> str:
        if not value:
            return ""
        regex_dims = {"骨干网络", "参数量", "FLOPs", "输入分辨率", "训练策略"}
        if dim in regex_dims:
            return "原文"  # 正则从论文表格/摘要抽取，属于原文直接给出
        if dim == "主要指标":
            return "原文" if degraded else "推算"  # 降级模式指标来自表格正则；LLM 模式为归纳
        return "推算"  # 创新点/方法/数据集/局限性为模型归纳

    @staticmethod
    def _metric_notes(cards: list[PaperCard]) -> list[str]:
        """跨论文指标差值自动计算：同一指标名在多篇论文间给出优劣排序。"""
        by_metric: dict[str, list[tuple[float, str]]] = {}
        for card in cards:
            for name, num in METRIC_RE.findall(card.metrics or ""):
                try:
                    by_metric.setdefault(name, []).append((float(num), card.title or card.paper_id))
                except ValueError:
                    continue
        notes: list[str] = []
        for name, vals in by_metric.items():
            if len(vals) < 2:
                continue
            vals.sort(reverse=True)
            best_v, best_p = vals[0]
            second_v, second_p = vals[1]
            # 数值相同：是并列，不能说成"高 0.0%"——那会把平局写成领先。
            if best_v == second_v:
                tied = [p for v, p in vals if v == best_v]
                notes.append(
                    f"{name}：{'、'.join(tied)} 并列（{best_v}），数值无差异"
                )
                continue
            if second_v > 0:
                delta = (best_v - second_v) / second_v * 100
                notes.append(
                    f"{name}：{best_p} 最优（{best_v}），较 {second_p}（{second_v}）高 {delta:.1f}%"
                )
        return notes

    @staticmethod
    def to_csv(resp: CompareResponse) -> str:
        """把对比表导出为 CSV（研究生写综述可直接复用）。"""
        import csv
        import io

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(resp.columns)
        for row in resp.rows:
            writer.writerow([row.get(col, "") for col in resp.columns])
        return buf.getvalue()

    # ------------------------------------------------------------------
    @staticmethod
    def _stub_cards(base: list[PaperCard], materials: list[str]) -> list[PaperCard]:
        for card, material in zip(base, materials):
            hits = METRIC_RE.findall(material)
            metrics = "，".join(f"{k}:{v}" for k, v in hits[:6]) if hits else "证据中未提及"
            card.metrics = metrics
            card.innovation = "证据中未提及（需配置 LLM 归纳）"
            card.method = "证据中未提及"
            card.dataset = "证据中未提及"
            card.contributions = []
        return base

    @staticmethod
    def _merge_cards(base: list[PaperCard], parsed: list[dict]) -> list[PaperCard]:
        by_id = {c["paper_id"]: c for c in parsed if c.get("paper_id")}
        for card in base:
            data = by_id.get(card.paper_id)
            if not data:
                card.innovation = card.innovation or "证据中未提及"
                continue
            card.innovation = str(data.get("innovation", "")) or "证据中未提及"
            card.method = str(data.get("method", "")) or "证据中未提及"
            card.dataset = str(data.get("dataset", "")) or "证据中未提及"
            card.metrics = str(data.get("metrics", "")) or "证据中未提及"
            card.contributions = [str(c) for c in data.get("contributions", [])][:5]
        return base


def _parse_cards(text: str) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            logger.warning("compare_json_parse_failed", extra={"extra_fields": {"raw": text[:200]}})
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    return data.get("cards", []) if isinstance(data, dict) else []


def _parse_summary(text: str) -> str:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return ""
    return str(data.get("summary", "")) if isinstance(data, dict) else ""


__all__ = ["ComparisonService"]
