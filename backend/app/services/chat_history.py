"""对话历史服务：会话 CRUD + 问答落库 + 上下文重建。

与检索/生成解耦：GenerationService 只依赖这里的 persist/load 两个动作，
路由层只依赖这里的 CRUD。
"""
from __future__ import annotations

from app.core.logging import get_logger
from app.pipelines.chunking import estimate_tokens
from app.repositories.chat_repo import ChatRepository
from app.schemas.chat import HistoryItem
from app.services.container import Container

logger = get_logger(__name__)

MAX_HISTORY_TURNS = 12        # 送入模型的历史轮数上限（防上下文膨胀）
HISTORY_TOKEN_BUDGET = 2000  # 历史上下文 token 预算，超预算从最旧处裁剪


class ChatHistoryService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.repo = ChatRepository(container.db)

    # ------------------------------------------------------------------ CRUD
    def create_session(self, paper_ids: list[str] | None = None, title: str = "") -> dict:
        return self.repo.create_session(paper_ids=paper_ids, title=title)

    def list_sessions(self, limit: int = 50) -> list[dict]:
        return self.repo.list_sessions(limit=limit)

    def get_session(self, session_id: str) -> dict:
        session = self.repo.get_session(session_id)
        session["messages"] = self.repo.list_messages(session_id)
        return session

    def delete_session(self, session_id: str) -> None:
        self.repo.delete_session(session_id)

    # ------------------------------------------------------------------ 落库
    def persist_qa(
        self,
        session_id: str,
        question: str,
        answer: str,
        citations: list | None = None,
        evidences: list | None = None,
        auto_title: bool = True,
    ) -> None:
        """一轮问答落库；首轮用问题自动生成会话标题。"""
        try:
            session = self.repo.get_session(session_id)
            first_turn = session["message_count"] == 0
            self.repo.add_message(session_id, "user", question)
            self.repo.add_message(
                session_id, "assistant", answer, citations=citations, evidences=evidences
            )
            if auto_title and first_turn:
                self.repo.touch_session(session_id, title=question)
        except Exception as exc:  # noqa: BLE001 - 历史落库失败不能影响回答
            logger.warning("chat_persist_failed", extra={"extra_fields": {
                "session_id": session_id, "err": str(exc)[:200],
            }})

    # ------------------------------------------------------------------ 上下文
    def load_history(self, session_id: str) -> list[HistoryItem]:
        """从数据库重建对话上下文（前端不传 history 时使用）。

        策略：锚定首轮（定义话题/论文）+ 最近 N-1 轮，再按 token 预算从最旧处裁剪。
        """
        if not session_id:
            return []
        try:
            messages = self.repo.list_messages(session_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("chat_history_load_failed", extra={"extra_fields": {
                "session_id": session_id, "err": str(exc)[:200],
            }})
            return []
        turns = build_turns(messages)
        return select_history(
            turns, max_turns=MAX_HISTORY_TURNS, token_budget=HISTORY_TOKEN_BUDGET
        )


def build_turns(messages: list[dict]) -> list[tuple[HistoryItem, HistoryItem]]:
    """把扁平消息流还原成完整的 (user, assistant) 轮次对，丢弃不完整的尾巴。"""
    turns: list[tuple[HistoryItem, HistoryItem]] = []
    pending_user: dict | None = None
    for m in messages:
        role = m.get("role")
        content = (m.get("content") or "").strip()
        if role == "user" and content:
            pending_user = m
        elif role == "assistant" and pending_user and content:
            turns.append(
                (HistoryItem(role="user", content=pending_user["content"]),
                 HistoryItem(role="assistant", content=content))
            )
            pending_user = None
    return turns


def select_history(
    turns: list[tuple[HistoryItem, HistoryItem]],
    max_turns: int = MAX_HISTORY_TURNS,
    token_budget: int = HISTORY_TOKEN_BUDGET,
) -> list[HistoryItem]:
    """从轮次中挑选送入模型的扁平历史。

    1) 轮数 ≤ max_turns：全取；否则锚定首轮 + 最近 max_turns-1 轮（首轮定义话题，避免指代消解失锚）。
    2) 再按 token 预算从最旧处裁剪，但始终保留最后一对完整问答。
    """
    if not turns:
        return []
    if len(turns) <= max_turns:
        selected = turns
    else:
        selected = [turns[0]] + turns[-(max_turns - 1):]
    selected = _trim_turns_to_budget(selected, token_budget)
    return [it for t in selected for it in t]


def _turn_tokens(turn: tuple[HistoryItem, HistoryItem]) -> int:
    return estimate_tokens(turn[0].content) + estimate_tokens(turn[1].content)


def _trim_turns_to_budget(
    turns: list[tuple[HistoryItem, HistoryItem]], budget: int
) -> list[tuple[HistoryItem, HistoryItem]]:
    """按整轮裁剪，始终保持 user→assistant 配对完整。

    从锚定首轮之后的最旧轮开始丢，最后才动锚定首轮；单轮也超预算时保留该轮
    （历史只是辅助上下文，生成阶段另有独立证据 token 预算兜底）。
    """
    if budget <= 0:
        return turns
    if sum(_turn_tokens(t) for t in turns) <= budget:
        return turns
    out = list(turns)
    i = 1  # 保护锚定首轮（index 0）
    while sum(_turn_tokens(t) for t in out) > budget and len(out) > 1:
        if i >= len(out):
            i = 1  # 绕回，开始动锚定首轮
        out.pop(i)
    return out
