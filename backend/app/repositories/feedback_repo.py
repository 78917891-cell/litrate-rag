"""用户反馈仓储：点赞/点踩 + 备注，用于 bad case 归因与评测集扩充。

反馈是「在线反馈迭代闭环」的数据底座：
记录一次问答的用户打分 → 统计低分样本 → 反哺 Prompt 调参与评测集扩充。
"""
from __future__ import annotations

from datetime import datetime, timezone

RATING_UP = "up"
RATING_DOWN = "down"
VALID_RATINGS = (RATING_UP, RATING_DOWN)


def _now() -> str:
    # 毫秒精度：同一秒内连点两次👍/👎时，created_at 仍能区分先后
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


class FeedbackRepository:
    def __init__(self, db) -> None:
        self.db = db

    def add(
        self,
        *,
        feedback_id: str,
        session_id: str = "",
        message_id: str = "",
        question: str = "",
        answer: str = "",
        rating: str,
        comment: str = "",
        error_type: str = "",
        paper_ids: list[str] | None = None,
    ) -> dict:
        import json

        if rating not in VALID_RATINGS:
            raise ValueError(f"rating 必须是 up/down，收到：{rating!r}")
        record = {
            "feedback_id": feedback_id,
            "session_id": session_id,
            "message_id": message_id,
            "question": question[:2000],
            "answer": answer[:8000],
            "rating": rating,
            "comment": comment[:2000],
            "error_type": error_type[:20],
            "paper_ids": json.dumps(list(paper_ids or []), ensure_ascii=False),
            "created_at": _now(),
        }
        self.db.execute(
            "INSERT INTO feedback(feedback_id,session_id,message_id,question,answer,"
            "rating,comment,error_type,paper_ids,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            tuple(record.values()),
        )
        return record

    def list_recent(self, limit: int = 100, rating: str = "") -> list[dict]:
        sql = (
            "SELECT feedback_id,session_id,message_id,question,answer,rating,comment,"
            "error_type,paper_ids,created_at FROM feedback"
        )
        params: list[object] = []
        if rating:
            sql += " WHERE rating=?"
            params.append(rating)
        # rowid 单调递增，作同毫秒/同秒场景下的决胜键，保证"最新在前"稳定成立
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        return self.db.query_all(sql, params)

    def stats(self) -> dict:
        """聚合统计：总数 / 好评 / 差评 / 好评率 + 按错误类型分布（用于 bad case 复盘）。"""
        rows = self.db.query_all(
            "SELECT rating, COUNT(*) AS n FROM feedback GROUP BY rating"
        )
        by_rating = {r["rating"]: r["n"] for r in rows}
        up = int(by_rating.get(RATING_UP, 0))
        down = int(by_rating.get(RATING_DOWN, 0))
        total = up + down
        by_error_type: dict[str, int] = {}
        for r in self.db.query_all(
            "SELECT error_type, COUNT(*) AS n FROM feedback "
            "WHERE rating='down' AND error_type<>'' GROUP BY error_type"
        ):
            by_error_type[r["error_type"]] = int(r["n"])
        return {
            "total": total,
            "up": up,
            "down": down,
            "up_rate": round(up / total, 4) if total else 0.0,
            "by_error_type": by_error_type,
        }
