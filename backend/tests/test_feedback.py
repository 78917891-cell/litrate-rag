"""用户反馈闭环：打分入库 / 统计 / bad case 清单。

用真实 SQLite（临时目录）跑仓储层——不用 mock，保住"集成测试不 mock 服务层"的底线。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.core.errors import BadRequestError
from app.repositories.db import Database
from app.repositories.feedback_repo import FeedbackRepository
from app.schemas.chat import FeedbackIn
from app.services.feedback import FeedbackService


@pytest.fixture()
def service(tmp_path: Path) -> FeedbackService:
    db = Database(tmp_path / "t.db")
    return FeedbackService(_FakeContainer(db))


class _FakeContainer:
    """只带 feedback 仓储的最小容器，避免拉起 embedding/向量等重依赖。"""

    def __init__(self, db: Database) -> None:
        self.feedback = FeedbackRepository(db)


def _in(**kw) -> FeedbackIn:
    base = dict(question="Figure 3 说明了什么？", answer="见 [E1] 第 4 页。", rating="up")
    base.update(kw)
    return FeedbackIn(**base)


class TestFeedbackSubmit:
    def test_submit_up_returns_id(self, service):
        out = service.submit(_in(rating="up", comment="引用很准"))
        assert out.feedback_id
        assert out.rating == "up"
        assert out.created_at

    def test_submit_down_with_comment(self, service):
        out = service.submit(_in(rating="down", comment="把 Table 2 的数值说错了"))
        assert out.rating == "down"
        bad = service.bad_cases()
        assert len(bad) == 1
        assert "Table 2" in bad[0]["comment"]

    def test_rating_validated_by_schema(self, service):
        with pytest.raises(Exception):
            service.submit(_in(rating="sideways"))

    def test_empty_context_rejected(self, service):
        with pytest.raises(BadRequestError):
            service.submit(_in(question="", answer=""))

    def test_repo_rejects_bad_rating(self, tmp_path):
        db = Database(tmp_path / "t.db")
        repo = FeedbackRepository(db)
        with pytest.raises(ValueError):
            repo.add(feedback_id="x", question="q", answer="a", rating="maybe")

    def test_paper_ids_roundtrip(self, service):
        service.submit(_in(paper_ids=["p1", "p2"]))
        rows = service.bad_cases()
        assert rows == []  # 好评不进 bad case
        stats = service.stats()
        assert stats.up == 1


class TestFeedbackStats:
    def test_stats_aggregates(self, service):
        for _ in range(3):
            service.submit(_in(rating="up"))
        for _ in range(1):
            service.submit(_in(rating="down"))
        stats = service.stats()
        assert stats.total == 4
        assert stats.up == 3
        assert stats.down == 1
        assert stats.up_rate == 0.75

    def test_stats_empty_is_zero_not_crash(self, service):
        stats = service.stats()
        assert stats.total == 0
        assert stats.up_rate == 0.0

    def test_bad_cases_limit(self, service):
        for i in range(6):
            service.submit(_in(rating="down", comment=f"bad-{i}"))
        assert len(service.bad_cases(limit=3)) == 3

    def test_bad_cases_newest_first(self, service):
        service.submit(_in(rating="down", comment="first"))
        service.submit(_in(rating="down", comment="second"))
        assert service.bad_cases()[0]["comment"] == "second"

    def test_error_type_stored_and_returned(self, service):
        out = service.submit(
            _in(rating="down", error_type="metric", comment="把 mIoU 数值说错了")
        )
        assert out.feedback_id
        bad = service.bad_cases()
        assert bad[0]["error_type"] == "metric"

    def test_error_type_schema_rejects_unknown(self, service):
        with pytest.raises(Exception):
            service.submit(_in(rating="down", error_type="not_a_type"))

    def test_stats_groups_by_error_type(self, service):
        service.submit(_in(rating="down", error_type="hallucination"))
        service.submit(_in(rating="down", error_type="metric"))
        service.submit(_in(rating="down", error_type="metric"))
        service.submit(_in(rating="up"))  # 好评不计入错误类型
        stats = service.stats()
        assert stats.by_error_type == {"hallucination": 1, "metric": 2}
        assert stats.down == 3
