"""论文库元数据过滤：关键词 / 年份 / venue / 作者，可组合。

用真实 SQLite（临时目录）跑仓储层，不 mock。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.repositories.db import Database
from app.repositories.paper_repo import PaperRepository


@pytest.fixture()
def repo(tmp_path: Path) -> PaperRepository:
    db = Database(tmp_path / "papers.db")
    return PaperRepository(db)


def _seed(repo: PaperRepository) -> None:
    """造 4 篇不同元数据的论文。"""
    specs = [
        ("p1", "Multi-Scale Vision Adapter", "Alice Smith, Bob Jones", "2024", "CVPR"),
        ("p2", "Sparse Attention for Long Documents", "Carol Lee, David Wu", "2023", "NeurIPS"),
        ("p3", "Another Vision Paper", "Alice Smith, Erin Zhang", "2024", "ICCV"),
        ("p4", "No Metadata Paper", "", "", ""),
    ]
    for pid, title, authors, year, venue in specs:
        repo.create(pid, title, f"/tmp/{pid}.pdf")
        repo.update(pid, authors=authors, year=year, venue=venue, abstract=f"abstract of {title}")


class TestSearch:
    def test_no_filter_returns_all(self, repo):
        _seed(repo)
        assert len(repo.search()) == 4

    def test_keyword_matches_title(self, repo):
        _seed(repo)
        hits = repo.search(q="vision")
        assert {p.paper_id for p in hits} == {"p1", "p3"}

    def test_keyword_matches_abstract(self, repo):
        _seed(repo)
        hits = repo.search(q="Sparse Attention")
        assert [p.paper_id for p in hits] == ["p2"]

    def test_year_filter(self, repo):
        _seed(repo)
        hits = repo.search(year="2024")
        assert {p.paper_id for p in hits} == {"p1", "p3"}

    def test_venue_filter(self, repo):
        _seed(repo)
        hits = repo.search(venue="NeurIPS")
        assert [p.paper_id for p in hits] == ["p2"]

    def test_author_filter(self, repo):
        _seed(repo)
        hits = repo.search(author="Alice Smith")
        assert {p.paper_id for p in hits} == {"p1", "p3"}

    def test_combined_filters(self, repo):
        _seed(repo)
        hits = repo.search(year="2024", venue="CVPR")
        assert [p.paper_id for p in hits] == ["p1"]

    def test_no_match_returns_empty(self, repo):
        _seed(repo)
        assert repo.search(q="nonexistent keyword") == []

    def test_like_wildcards_escaped(self, repo):
        _seed(repo)
        # 用户输入 % 不应匹配全部
        assert repo.search(q="%") == []

    def test_empty_string_filters_ignored(self, repo):
        _seed(repo)
        assert len(repo.search(q="", year="", venue="", author="")) == 4


class TestFacets:
    def test_years_and_venues(self, repo):
        _seed(repo)
        facets = repo.facets()
        assert facets["years"] == ["2024", "2023"]  # 倒序
        assert facets["venues"] == ["CVPR", "ICCV", "NeurIPS"]  # 字典序

    def test_empty_db(self, repo):
        assert repo.facets() == {"years": [], "venues": []}
