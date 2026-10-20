"""多篇论文横向对比：创新点 / 方法 / 数据集 / 指标 表格。"""
from __future__ import annotations

import json
import re
import time

from app.core.logging import get_logger
from app.pipelines.prompts import PROMPT_VERSION, build_compare_messages
from app.schemas.chat import CompareRequest, CompareResponse, PaperCard
from app.services.container import Container
from app.services.retrieval import RetrievalService

logger = get_logger(__name__)

COMPARE_QUERY = "创新点 方法 数据集 指标 实验结果 contribution method dataset metric"
METRIC_RE = re.compile(
    r"(mAP|AP50|AP|Top-1|Top-5|Accuracy|Acc|F1|PSNR|SSIM|BLEU|AUROC|AUC|IoU|FID|IS)"
    r"[^0-9]{0,12}(\d{1,3}\.\d{1,2})",
    re.I,
)


class ComparisonService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.retrieval = RetrievalService(container)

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
            base_cards.append(
                PaperCard(
                    paper_id=paper_id,
                    title=paper.title,
                    authors=paper.authors,
                    year=paper.year,
                    venue=paper.venue,
                )
            )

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
        rows: list[dict[str, str]] = []
        for dim, getter in (
            ("核心创新点", lambda c: c.innovation),
            ("方法要点", lambda c: c.method),
            ("数据集", lambda c: c.dataset),
            ("主要指标", lambda c: c.metrics),
        ):
            row: dict[str, str] = {"对比维度": dim}
            for card in cards:
                row[card.title or card.paper_id] = getter(card)
            rows.append(row)

        logger.info(
            "compare_done",
            extra={"extra_fields": {
                "papers": len(req.paper_ids),
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }},
        )
        return CompareResponse(columns=columns, rows=rows, cards=cards, summary=summary, degraded=degraded)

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
