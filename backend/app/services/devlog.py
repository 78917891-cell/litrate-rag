"""开发日志服务：把每一次模型调用的 Prompt / 输出 / 耗时落盘，形成可复现链路。

比赛硬性要求「全链路 Prompt 留痕」，这里就是单一出口：
所有模型调用都必须经过 DevLogService.record()，禁止私自调模型。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.logging import get_logger
from app.schemas.devlog import DevLogRecord

logger = get_logger(__name__)

MAX_PROMPT_CHARS = 8000
MAX_OUTPUT_CHARS = 6000


class DevLogService:
    def __init__(self, log_dir: Path) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- 写入
    def record(
        self,
        kind: str,
        *,
        provider: str = "",
        model: str = "",
        messages: list[dict] | None = None,
        prompt: str = "",
        output: str = "",
        elapsed_ms: int = 0,
        paper_id: str = "",
        request_id: str = "",
        degraded: bool = False,
        tags: list[str] | None = None,
    ) -> DevLogRecord:
        ts = datetime.now(timezone.utc)
        if not prompt and messages:
            prompt = render_messages(messages)
        record = DevLogRecord(
            id=uuid.uuid4().hex[:12],
            ts=ts.isoformat(timespec="milliseconds"),
            request_id=request_id,
            kind=kind,
            provider=provider,
            model=model,
            paper_id=paper_id,
            prompt=prompt[:MAX_PROMPT_CHARS],
            output=output[:MAX_OUTPUT_CHARS],
            elapsed_ms=elapsed_ms,
            degraded=degraded,
            tags=tags or [],
        )
        path = self.log_dir / f"{ts.date().isoformat()}.jsonl"
        try:
            with path.open("a", encoding="utf-8") as f:
                f.write(record.model_dump_json() + "\n")
        except OSError as exc:  # 日志落盘失败不能影响主流程
            logger.warning("devlog_write_failed", extra={"extra_fields": {"err": str(exc)}})
        return record

    # ---------------------------------------------------------------- 读取
    def list(
        self,
        *,
        kind: str | None = None,
        paper_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DevLogRecord]:
        if limit <= 0 or limit > 1000:
            limit = 100
        files = sorted(self.log_dir.glob("*.jsonl"), reverse=True)
        matched: list[DevLogRecord] = []
        for file in files:
            try:
                lines = file.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                if not line.strip():
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if kind and raw.get("kind") != kind:
                    continue
                if paper_id and raw.get("paper_id") != paper_id:
                    continue
                matched.append(DevLogRecord(**raw))
                if len(matched) >= offset + limit:
                    break
            if len(matched) >= offset + limit:
                break
        return matched[offset : offset + limit]

    def count(self) -> int:
        return sum(1 for f in self.log_dir.glob("*.jsonl") for _ in open(f, encoding="utf-8"))

    def export_markdown(self, limit: int = 200) -> str:
        items = self.list(limit=limit)
        items.reverse()
        lines = ["# Literag Prompt 演进日志", ""]
        lines.append(f"> 导出时间：{datetime.now(timezone.utc).isoformat(timespec='seconds')}")
        lines.append(f"> 记录条数：{len(items)}")
        lines.append("")
        for item in items:
            lines.append(f"## [{item.kind}] {item.ts} · {item.provider}/{item.model}")
            lines.append("")
            lines.append("**Prompt**")
            lines.append("")
            lines.append("```text")
            lines.append(item.prompt or "(空)")
            lines.append("```")
            lines.append("")
            lines.append("**Output**")
            lines.append("")
            lines.append("```text")
            lines.append(item.output or "(空)")
            lines.append("```")
            lines.append("")
        return "\n".join(lines)


def render_messages(messages: list[dict]) -> str:
    """把结构化 messages 渲染成可阅读的文本，供日志与复盘使用。"""
    buf: list[str] = []
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content")
        if isinstance(content, str):
            buf.append(f"<{role}>\n{content}")
            continue
        parts: list[str] = []
        for part in content or []:
            if part.get("type") == "text":
                parts.append(part.get("text", ""))
            elif part.get("type") == "image":
                parts.append(f"[IMAGE: {part.get('ref')}]")
        buf.append(f"<{role}>\n" + "\n".join(parts))
    return "\n\n".join(buf)


__all__ = ["DevLogService", "render_messages"]
