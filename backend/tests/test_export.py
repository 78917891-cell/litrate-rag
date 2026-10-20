"""导出功能：BibTeX 生成 + 无依赖 docx 生成。"""
from __future__ import annotations

import io
import zipfile

from app.domain.entities import Paper
from app.services.export_service import (
    build_bibtex,
    messages_to_docx,
    paper_to_bibtex,
)


def _paper(**kw) -> Paper:
    pid = kw.pop("paper_id", "abc123")
    return Paper(paper_id=pid, **kw)


class TestBibtex:
    def test_basic_article(self):
        p = _paper(title="Multi-Scale Vision Adapter for Dense Prediction",
                   authors="John Smith, Jane Doe", year="2024", venue="")
        bib = paper_to_bibtex(p)
        assert bib.startswith("@article{")
        assert "title = {Multi-Scale Vision Adapter for Dense Prediction}" in bib
        assert "author = {Smith, John and Doe, Jane}" in bib
        assert "year = {2024}" in bib
        assert "note = {Literag paper_id: abc123}" in bib
        assert bib.rstrip().endswith("}")

    def test_venue_becomes_inproceedings(self):
        p = _paper(title="Token Merging", authors="Some One", year="2023", venue="CVPR")
        bib = paper_to_bibtex(p)
        assert bib.startswith("@inproceedings{")
        assert "booktitle = {CVPR}" in bib

    def test_citekey_stable_and_readable(self):
        p = _paper(title="Multi-Scale Vision Adapter", authors="john.smith@uni.edu", year="2024")
        key = paper_to_bibtex(p).split("{", 1)[1].split(",", 1)[0]
        assert key.startswith("johnsmith2024")
        # 不带作者时退化到标题首词
        p2 = _paper(title="Adapter Net", authors="", year="2021")
        assert paper_to_bibtex(p2).split("{", 1)[1].split(",", 1)[0].startswith("adapter")

    def test_missing_metadata_still_valid(self):
        p = _paper(title="Untitled Work", authors="", year="", venue="")
        bib = paper_to_bibtex(p)
        assert "@article{" in bib
        assert "title = {Untitled Work}" in bib

    def test_batch_dedup_keys(self):
        p1 = _paper(paper_id="a", title="Same Title", authors="A B", year="2024")
        p2 = _paper(paper_id="b", title="Same Title", authors="A B", year="2024")
        bib = build_bibtex([p1, p2])
        assert bib.count("@article{") == 2
        assert "b2024title" in bib and "b2024title2" in bib


class TestDocx:
    def test_docx_is_valid_zip_with_document_xml(self):
        data = messages_to_docx(
            "研读笔记", [type("M", (), {"role": "user", "content": "问题内容"})(),
                         type("M", (), {"role": "assistant", "content": "回答内容"})()]
        )
        assert isinstance(data, bytes)
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        assert "[Content_Types].xml" in names
        assert "word/document.xml" in names
        xml = z.read("word/document.xml").decode("utf-8")
        assert "研读笔记" in xml
        assert "问题内容" in xml and "回答内容" in xml

    def test_docx_escapes_xml(self):
        data = messages_to_docx("t", [type("M", (), {"role": "user", "content": "a & b <c>"})()])
        z = zipfile.ZipFile(io.BytesIO(data))
        xml = z.read("word/document.xml").decode("utf-8")
        assert "a &amp; b &lt;c&gt;" in xml
