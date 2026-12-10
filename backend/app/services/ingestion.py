"""离线 Ingestion 管线：上传后后台自动跑完 解析 → 增强 → 分块 → 向量化 → 建稀疏索引。

演示稳定性相关的设计都集中在这里：
1. 解析结果落盘缓存（按文件内容 sha256）—— 重复上传同一篇论文秒级完成；
2. 解析有超时上限，超时报可读错误而不是把请求挂死；
3. MinerU 解析失败自动回退 PyMuPDF，不让一次解析问题毁掉整场演示；
4. 加密 / 损坏 / 扫描版 PDF 给出可操作的中文提示；
5. 整条管线串行化（asyncio.Lock）—— 批量上传排队入库，不与 Qdrant 本地写抢锁。
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from app.adapters.pdf_parser import PdfParser, PyMuPdfParser
from app.core.errors import PaperParseError
from app.core.logging import get_logger
from app.domain.entities import ElementType, Paper, ParsedDocument
from app.pipelines.chunking import build_chunks
from app.pipelines.prompts import (
    PROMPT_VERSION,
    build_table_summary_messages,
    build_vlm_figure_messages,
)
from app.services.cache import ParseCache, copy_cached_images
from app.services.container import Container, rebuild_bm25

logger = get_logger(__name__)

EMBED_BATCH = 24


class IngestionService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self._lock = asyncio.Lock()
        self.parse_cache = ParseCache(container.settings.DATA_DIR / "cache",
                                      container.settings.CACHE_ENABLED)

    # ------------------------------------------------------------------ 主流程
    async def ingest(self, paper_id: str) -> Paper:
        async with self._lock:
            return await self._ingest_locked(paper_id)

    async def _ingest_locked(self, paper_id: str) -> Paper:
        started = time.perf_counter()
        repo = self.c.papers
        paper = repo.get(paper_id)
        if paper is None or not paper.file_path:
            raise FileNotFoundError(f"论文文件缺失：{paper_id}")

        try:
            repo.update(paper_id, status="parsing", message="正在解析版面…")
            doc, from_cache = await self._parse_document(paper_id, paper)

            logger.info(
                "parse_done",
                extra={"extra_fields": {
                    "paper_id": paper_id,
                    "engine": doc.engine,
                    "cached": from_cache,
                    "elements": len(doc.elements),
                }},
            )

            repo.update(
                paper_id,
                status="embedding",
                message="正在生成图表理解与向量入库…",
                title=doc.title[:300] or paper.title,
                authors=doc.authors[:300],
                year=doc.year,
                venue=doc.venue[:200],
                abstract=doc.abstract,
                page_count=doc.page_count,
                parse_engine=doc.engine,
                outline_json=_outline_json(doc.outline),
            )

            # ---- 多模态元素增强：图 → VLM 结构化 caption；表 → LLM 摘要 ----
            await self._enhance_elements(paper_id, doc)

            repo.replace_elements(paper_id, doc.elements)

            # ---- 层级化分块 ----
            chunks = build_chunks(doc.elements, paper_id, doc.title)
            await self._index_chunks(paper_id, chunks)

            counts = _count(doc.elements)
            repo.update(
                paper_id,
                status="ready",
                message="",
                n_text=counts["text"],
                n_figure=counts["figure"],
                n_table=counts["table"],
                n_formula=counts["formula"],
                n_chunk=sum(1 for c in chunks if c.indexed),
            )

            rebuilt = rebuild_bm25(self.c)
            elapsed = int((time.perf_counter() - started) * 1000)
            self.c.devlog.record(
                "ingest",
                provider=doc.engine,
                model=self.c.vlm.model,
                prompt=(
                    f"[Ingestion] 引擎={doc.engine} 缓存命中={from_cache} "
                    f"页数={doc.page_count} 元素数={len(doc.elements)} "
                    f"prompt_version={PROMPT_VERSION}"
                ),
                output=(
                    f"标题={doc.title[:120]} 图={counts['figure']} 表={counts['table']} "
                    f"公式={counts['formula']} 正文={counts['text']} "
                    f"分块={sum(1 for c in chunks if c.indexed)} BM25文档={rebuilt}"
                ),
                elapsed_ms=elapsed,
                paper_id=paper_id,
                tags=["ingestion", f"engine:{doc.engine}", "cache_hit" if from_cache else "cache_miss"],
            )
            logger.info(
                "ingest_done",
                extra={"extra_fields": {"paper_id": paper_id, "elapsed_ms": elapsed, "cached": from_cache}},
            )
            return repo.get(paper_id)  # type: ignore[return-value]

        except PaperParseError as exc:
            # 已经是可读的业务错误，原样透传给前端（消息里带可操作建议）
            self.c.papers.update(paper_id, status="failed", message=str(exc)[:500])
            self.c.devlog.record(
                "ingest_error",
                paper_id=paper_id,
                output=str(exc)[:1000],
                degraded=True,
                tags=["ingestion", "parse"],
            )
            raise
        except Exception as exc:  # noqa: BLE001 - 任何失败都要落到论文状态上
            logger.exception(
                "ingest_failed", extra={"extra_fields": {"paper_id": paper_id, "err": str(exc)[:300]}}
            )
            self.c.papers.update(paper_id, status="failed", message=str(exc)[:500])
            self.c.devlog.record(
                "ingest_error",
                paper_id=paper_id,
                output=str(exc)[:1000],
                degraded=True,
                tags=["ingestion", "error"],
            )
            raise

    async def reindex(self, paper_id: str) -> int:
        """不重解析 PDF，用已入库 elements 重建分块与索引。

        用途：分块/索引策略升级后（例如新增章节上下文头），无需重新上传论文，
        也无需再次调用 VLM/LLM；只重跑分块、embedding 与 BM25 重建。
        """
        async with self._lock:
            paper = self.c.papers.get(paper_id)
            if paper is None:
                raise FileNotFoundError(f"论文不存在：{paper_id}")
            elements = self.c.papers.list_elements(paper_id)
            if not elements:
                raise ValueError(f"论文没有可重建的版面元素：{paper_id}")

            chunks = build_chunks(elements, paper_id, paper.title)
            await self._index_chunks(paper_id, chunks)
            rebuilt = rebuild_bm25(self.c)
            self.c.devlog.record(
                "reindex",
                provider=self.c.embedder.name,
                model=getattr(self.c.embedder, "_model_name", self.c.embedder.name),
                prompt=f"[Reindex] {paper_id} elements={len(elements)}",
                output=f"chunks={sum(1 for c in chunks if c.indexed)} bm25={rebuilt}",
                paper_id=paper_id,
                tags=["ingestion", "reindex"],
            )
            return rebuilt

    # ------------------------------------------------------------------ 解析（带缓存与回退）
    async def _parse_document(self, paper_id: str, paper: Paper) -> tuple[ParsedDocument, bool]:
        content_hash = paper.content_hash

        # 1) 命中解析缓存 → 直接复用，图片复制到当前论文目录
        if content_hash:
            cached = self.parse_cache.get(content_hash)
            if cached is not None:
                names = [e.image_url for e in cached.elements if e.image_url]
                copy_cached_images(
                    self.parse_cache.image_dir(content_hash),
                    self.c.storage.asset_dir_for(paper_id),
                    names,
                )
                _rebind_doc(cached, paper_id)
                return cached, True

        # 2) 真正解析：带超时；MinerU 失败自动回退 PyMuPDF
        pdf_path = Path(paper.file_path)
        work_dir = self.c.storage.parse_dir_for(paper_id)
        primary = self.c.pdf_parser
        try:
            doc = await self._run_parser(primary, pdf_path, work_dir, paper_id)
        except Exception as exc:  # noqa: BLE001
            if isinstance(primary, PyMuPdfParser):
                raise
            logger.warning(
                "parser_fallback",
                extra={"extra_fields": {
                    "paper_id": paper_id,
                    "engine": primary.engine,
                    "reason": str(exc)[:200],
                    "fallback": "pymupdf",
                }},
            )
            doc = await self._run_parser(
                PyMuPdfParser(self.c.storage.asset_dir_for), pdf_path, work_dir, paper_id
            )

        if content_hash:
            self.parse_cache.put(content_hash, doc)
        return doc, False

    async def _run_parser(
        self, parser: PdfParser, pdf_path: Path, work_dir: Path, paper_id: str
    ) -> ParsedDocument:
        timeout = self.c.settings.PARSE_TIMEOUT_S
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(parser.parse, pdf_path, work_dir, paper_id),
                timeout=timeout,
            )
        except asyncio.TimeoutError as exc:
            raise PaperParseError(
                f"论文解析超时（>{timeout}s），文件可能过大或为扫描版",
                details={"file": pdf_path.name},
            ) from exc

    # ------------------------------------------------------------------ 向量化
    async def _index_chunks(self, paper_id: str, chunks) -> None:
        targets = [c for c in chunks if c.indexed]
        if not targets:
            return

        # 幂等：先清掉该论文的旧向量与旧分块
        await asyncio.to_thread(self.c.vector.delete_by_paper, paper_id)
        self.c.papers.replace_chunks(paper_id, chunks)

        vectors: list[list[float]] = []
        for i in range(0, len(targets), EMBED_BATCH):
            batch = targets[i : i + EMBED_BATCH]
            vecs = await self.c.embedder.embed([c.text for c in batch])
            vectors.extend(vecs)

        items = [
            (
                c.chunk_id,
                vec,
                {
                    "paper_id": c.paper_id,
                    "element_type": c.element_type.value,
                    "page": c.page,
                    "section": c.section_path,
                    "image_url": c.image_url,
                    "figure_no": c.figure_no,
                    "table_no": c.table_no,
                },
            )
            for c, vec in zip(targets, vectors)
        ]
        await asyncio.to_thread(self.c.vector.upsert, items, dim=self.c.settings.EMBED_DIM)
        self.c.devlog.record(
            "embed",
            provider=self.c.embedder.name,
            model=getattr(self.c.embedder, "_model_name", self.c.embedder.name),
            prompt=f"[Embed] {len(targets)} chunks of paper {paper_id}",
            output=f"dim={self.c.settings.EMBED_DIM} vectors={len(items)}",
            paper_id=paper_id,
            tags=["ingestion", "embed"],
        )

    # ------------------------------------------------------------------ 元素增强
    async def _enhance_elements(self, paper_id: str, doc: ParsedDocument) -> None:
        """图 → VLM 结构化 caption；表 → LLM 摘要。

        只有原本没有图注/表题时才调用，避免浪费算力与 token。
        任何失败都不影响入库，只是该元素少一段增强文本。
        """
        figures = [e for e in doc.elements if e.element_type is ElementType.figure]
        for el in figures[: self.c.settings.MAX_VLM_FIGURES]:
            if len(el.caption or "") >= 15:
                continue
            img = self._figure_path(paper_id, el.image_url)
            if img is None or self.c.vlm.is_stub:
                continue
            try:
                msgs = build_vlm_figure_messages("请描述这张图在论文中的作用", img)
                result = await self.c.vlm.chat(msgs, temperature=0.1, max_tokens=600)
                note = result.text.strip()
                el.caption = (f"{el.caption} {note}").strip() or note
                el.text = el.caption
                self.c.devlog.record(
                    "vlm",
                    provider=result.provider,
                    model=result.model,
                    messages=[m.to_log() for m in msgs],
                    output=note,
                    elapsed_ms=result.elapsed_ms,
                    paper_id=paper_id,
                    tags=["ingestion", "figure_caption", PROMPT_VERSION],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "figure_caption_failed",
                    extra={"extra_fields": {"paper_id": paper_id, "err": str(exc)[:200]}},
                )

        tables = [e for e in doc.elements if e.element_type is ElementType.table]
        for el in tables[: self.c.settings.MAX_VLM_FIGURES]:
            if len(el.caption or "") >= 8 or not el.text or self.c.llm.is_stub:
                continue
            try:
                msgs = build_table_summary_messages(el.text)
                result = await self.c.llm.chat(msgs, temperature=0.1, max_tokens=400)
                el.caption = result.text.strip()[:300]
                self.c.devlog.record(
                    "generate",
                    provider=result.provider,
                    model=result.model,
                    messages=[m.to_log() for m in msgs],
                    output=el.caption,
                    elapsed_ms=result.elapsed_ms,
                    paper_id=paper_id,
                    tags=["ingestion", "table_summary", PROMPT_VERSION],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "table_summary_failed",
                    extra={"extra_fields": {"paper_id": paper_id, "err": str(exc)[:200]}},
                )

    def _figure_path(self, paper_id: str, image_url: str) -> Path | None:
        if not image_url:
            return None
        name = image_url.rsplit("/", 1)[-1]
        from app.services.container import asset_path

        return asset_path(self.c, paper_id, name)

    # ------------------------------------------------------------------ 删除
    async def drop_paper(self, paper_id: str) -> None:
        """级联清理：向量 + 分块 + 版面切图 + 解析中间产物。"""
        async with self._lock:
            await asyncio.to_thread(self.c.vector.delete_by_paper, paper_id)
            self.c.papers.delete(paper_id)
            self.c.storage.remove_paper_files(paper_id)
            rebuild_bm25(self.c)


# ======================================================================
# 工具
# ======================================================================
def _rebind_doc(doc: ParsedDocument, paper_id: str) -> None:
    """把缓存里的解析结果改挂到新的 paper_id 上（元素 ID / 大纲 ID / 图片 URL）。"""

    def rebind_id(old: str) -> str:
        suffix = old.split("-", 1)[1] if "-" in old else old
        return f"{paper_id}-{suffix}"

    for el in doc.elements:
        el.paper_id = paper_id
        el.element_id = rebind_id(el.element_id)
        if el.image_url:
            el.image_url = f"/api/v1/papers/{paper_id}/assets/{el.image_url.rsplit('/', 1)[-1]}"

    def rebind_section(s) -> None:
        s.id = rebind_id(s.id)
        for child in s.children:
            rebind_section(child)

    for s in doc.outline:
        rebind_section(s)


def _count(elements) -> dict[str, int]:
    counts = {"text": 0, "figure": 0, "table": 0, "formula": 0}
    for el in elements:
        if el.element_type is ElementType.text:
            counts["text"] += 1
        elif el.element_type is ElementType.figure:
            counts["figure"] += 1
        elif el.element_type is ElementType.table:
            counts["table"] += 1
        elif el.element_type is ElementType.formula:
            counts["formula"] += 1
    return counts


def _outline_json(outline) -> str:
    import json

    def node(n) -> dict:
        return {
            "id": n.id,
            "title": n.title,
            "level": n.level,
            "page": n.page,
            "children": [node(c) for c in n.children],
        }

    return json.dumps([node(n) for n in outline], ensure_ascii=False)


__all__ = ["IngestionService"]
