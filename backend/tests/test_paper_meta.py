"""学术元数据抽取：venue / year / authors 的保守识别。

这些函数跑在论文入库时，抽错会污染论文库筛选与对比，
所以用例同时覆盖「该认出来」和「不该瞎认」两类场景。
"""
from __future__ import annotations

from app.adapters.paper_meta import extract_paper_meta, guess_authors, guess_venue, guess_year


class TestGuessVenue:
    def test_cvpr_full_name(self):
        assert guess_venue("Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition") == "CVPR"

    def test_neurips_abbrev(self):
        assert guess_venue("Advances in Neural Information Processing Systems 36 (NeurIPS 2023)") == "NeurIPS"

    def test_iclr(self):
        assert guess_venue("Published as a conference paper at ICLR 2024") == "ICLR"

    def test_acm_mm_before_bare_acm(self):
        assert guess_venue("ACM Multimedia 2024") == "ACM MM"

    def test_arxiv_preprint(self):
        assert guess_venue("arXiv preprint arXiv:2403.12345") == "arXiv"

    def test_unknown_returns_empty(self):
        assert guess_venue("A Workshop on Something Niche 2024") == ""

    def test_case_insensitive(self):
        assert guess_venue("accepted by cvpr") == "CVPR"


class TestGuessYear:
    def test_year_in_header(self):
        text = "Multi-Scale Vision Adapter\nAlice Smith, Bob Jones\nCVPR 2024\n\nAbstract..."
        assert guess_year(text) == "2024"

    def test_ignores_reference_years_at_bottom(self):
        text = "Great Paper\nAlice Smith\n\n" + "\n".join(f"[{i}] Some old work, 2015." for i in range(30))
        assert guess_year(text) == ""

    def test_rejects_absurd_year(self):
        assert guess_year("Paper\n1899") == ""


class TestGuessAuthors:
    def test_author_line_after_title(self):
        text = "Deep Network for X\nAlice Smith, Bob Jones, Carol Lee\nCVPR 2024\nAbstract..."
        assert guess_authors(text, title="Deep Network for X") == "Alice Smith, Bob Jones, Carol Lee"

    def test_skips_email_and_url_lines(self):
        text = "Deep Network for X\nalice@example.com\nAlice Smith, Bob Jones\nAbstract"
        assert guess_authors(text, title="Deep Network for X") == "Alice Smith, Bob Jones"

    def test_stops_at_abstract(self):
        text = "Deep Network for X\nAbstract\nThis paper studies..."
        assert guess_authors(text, title="Deep Network for X") == ""

    def test_no_author_line_returns_empty(self):
        text = "Deep Network for X\n1 Introduction\nBlah blah."
        assert guess_authors(text, title="Deep Network for X") == ""


class TestExtractPaperMeta:
    def test_full_metadata(self):
        text = (
            "Multi-Scale Vision Adapter\n"
            "Alice Smith, Bob Jones\n"
            "CVPR 2024\n"
            "\n"
            "Abstract\nWe propose..."
        )
        meta = extract_paper_meta(text, title="Multi-Scale Vision Adapter")
        assert meta == {"authors": "Alice Smith, Bob Jones", "year": "2024", "venue": "CVPR"}

    def test_arxiv_year_from_id(self):
        text = "Some Preprint Title\nAlice Smith\narXiv:2403.12345\nAbstract"
        meta = extract_paper_meta(text, title="Some Preprint Title")
        assert meta["venue"] == "arXiv"
        assert meta["year"] == "2024"

    def test_empty_text_all_empty(self):
        assert extract_paper_meta("") == {"authors": "", "year": "", "venue": ""}
