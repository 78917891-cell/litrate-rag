"""多轮对话上下文窗口管理：轮次重建 + 锚定首轮 + token 预算裁剪。"""
from __future__ import annotations

from app.schemas.chat import HistoryItem
from app.services.chat_history import build_turns, select_history


def _turn(q: str, a: str) -> tuple[HistoryItem, HistoryItem]:
    return HistoryItem(role="user", content=q), HistoryItem(role="assistant", content=a)


def _msgs(turns):
    out = []
    for q, a in turns:
        out.append({"role": "user", "content": q})
        out.append({"role": "assistant", "content": a})
    return out


class TestBuildTurns:
    def test_pairs_complete_turns(self):
        msgs = _msgs([("q1", "a1"), ("q2", "a2")])
        turns = build_turns(msgs)
        assert len(turns) == 2
        assert turns[0][0].content == "q1" and turns[0][1].content == "a1"

    def test_drops_dangling_user(self):
        msgs = [{"role": "user", "content": "q1"}, {"role": "user", "content": "q2"}]
        assert build_turns(msgs) == []

    def test_drops_empty_content(self):
        msgs = [{"role": "user", "content": "  "}, {"role": "assistant", "content": "a"}]
        assert build_turns(msgs) == []

    def test_handles_non_dict_records(self):
        # 数据库记录的宽松解析：缺字段不崩
        assert build_turns([{"role": "user"}]) == []


class TestSelectHistory:
    def test_empty(self):
        assert select_history([]) == []

    def test_under_cap_returns_all(self):
        turns = [_turn(f"q{i}", f"a{i}") for i in range(5)]
        items = select_history(turns, max_turns=12)
        assert len(items) == 10
        assert items[0].content == "q0"
        assert items[-1].content == "a4"

    def test_anchors_first_turn_when_over_cap(self):
        turns = [_turn(f"q{i}", f"a{i}") for i in range(20)]
        items = select_history(turns, max_turns=4)
        # 4 轮 = 8 条；首轮 + 最近 3 轮
        assert len(items) == 8
        assert items[0].content == "q0"        # 锚定首轮
        assert items[1].content == "a0"
        assert items[-2].content == "q19"       # 最近一轮
        assert items[-1].content == "a19"

    def test_always_complete_pairs(self):
        turns = [_turn(f"q{i}", f"a{i}") for i in range(15)]
        items = select_history(turns, max_turns=3)
        assert len(items) % 2 == 0
        assert items[-1].role == "assistant"

    def test_token_budget_trims_oldest(self):
        # 构造超长历史，预算很小，应裁剪掉前面内容但仍保留最后一对
        big = HistoryItem(role="user", content="x " * 500)
        turns = [(big, HistoryItem(role="assistant", content="y " * 500)) for _ in range(10)]
        items = select_history(turns, max_turns=20, token_budget=120)
        assert len(items) >= 2
        assert len(items) % 2 == 0
        assert items[-1].role == "assistant"
        # 总 token 应被压到预算附近；单轮（一对）本身超预算时保留该轮
        from app.pipelines.chunking import estimate_tokens
        total = sum(estimate_tokens(i.content) for i in items)
        assert total <= 120 + 50 or len(items) == 2

    def test_anchor_preserved_before_middle(self):
        # 预算不足以保留全部时，应先丢中间旧轮、最后才动锚定首轮
        turns = [_turn(f"q{i} short", f"a{i} short") for i in range(10)]
        items = select_history(turns, max_turns=10, token_budget=60)
        # 短文本每条约 3~5 token，60 预算约容纳 6~10 条；首轮 q0 应仍在
        assert items[0].content == "q0 short"
