"""链路可观测性：结构化事件 + 阈值告警 + bad case 聚合（OBS-1）。

和已有 `devlog` 的分工：
- `devlog` 记**Prompt 与输出全文**，服务「比赛要求全链路 Prompt 留痕」；
- 本模块记**机器可聚合的指标与事件**（召回 / 重排分 / token / 降级 / 告警），
  服务「为什么这次答案差」与 CI 告警。两者互补，不是重复。

三条硬约束：
1. **观测失败绝不影响回答**。文件写不进去、字段序列化失败一律吞掉并打 warning；
2. **密钥永不落盘**。事件里的自由文本经 `logging._mask_text` 同款规则打码；
3. **阈值只告警、不改行为**。观测模块不参与检索/生成的决策，避免「打开监控导致结果变了」。

事件格式（每行一条 JSON）：
    {"schema": "literag.observability.v1", "ts": "...", "request_id": "...",
     "event": "retrieval", "attrs": {...}}
"""
from __future__ import annotations

import json
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.logging import _mask_value, get_logger, get_request_id

logger = get_logger(__name__)

OBS_SCHEMA = "literag.observability.v1"

# 默认告警线；可用 Settings 的 OBS_* 覆盖。
# 只写「明显不对劲」的线，避免告警疲劳：一次请求慢 3 秒、token 预算用掉 90%、任何降级。
DEFAULT_ALERTS: dict[str, float] = {
    "slow_ms": 3000.0,
    "token_utilization": 0.9,
    # 5xx 一次就告警：它不是「慢」，是请求已经失败
    "error_5xx": 1.0,
}

_EVENTS: ContextVar[list[dict] | None] = ContextVar("literag_obs_events", default=None)
_current_obs: ContextVar[Any] = ContextVar("literag_obs_service", default=None)
# 一次请求内累计的 LLM token，由各调用点用 add_tokens 累加。
# 不放在事件里逐条相加：流式响应拿不到 usage，但反思/忠实度等旁路调用拿得到，
# 只有「请求级累计」才能把一次回答真正烧掉的 token 说清楚。
_TOKENS: ContextVar[dict[str, float] | None] = ContextVar("literag_obs_tokens", default=None)


def token_usage(usage: dict | None) -> dict[str, float]:
    """把各家 OpenAI 兼容端点的 usage 归一成三个数；缺失/脏值按 0 处理。"""

    def num(*keys: str) -> float:
        for key in keys:
            value = (usage or {}).get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        return 0.0

    prompt = num("prompt_tokens", "input_tokens")
    completion = num("completion_tokens", "output_tokens")
    total = num("total_tokens") or (prompt + completion)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "tokens_total": total,
    }


def bind_tokens() -> tuple[dict[str, float], Any]:
    acc = token_usage({})
    return acc, _TOKENS.set(acc)


def reset_tokens(token: Any) -> None:
    _TOKENS.reset(token)


def add_tokens(usage: dict | None) -> dict[str, float]:
    """累加本次调用的 token；没有绑定上下文时返回本次值，不影响调用方。"""
    inc = token_usage(usage)
    acc = _TOKENS.get()
    if acc is None:
        return inc
    for key in inc:
        acc[key] += inc[key]
    return dict(acc)


def current_tokens() -> dict[str, float]:
    return dict(_TOKENS.get() or token_usage({}))


@dataclass
class ObservabilityService:
    """只负责追加写与读取；没有状态锁，多协程写同一行原子性由 OS append 保证。"""

    path: Path
    enabled: bool = True
    alerts: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_ALERTS))
    # 降级默认告警；OBS_DEGRADE_ALERT=0 时只记录事件，避免降级密集时刷屏
    degrade_alert: bool = True

    def emit(self, event: str, *, request_id: str = "", **attrs: Any) -> dict:
        rid = request_id or get_request_id()
        payload: dict[str, Any] = {
            "schema": OBS_SCHEMA,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "request_id": rid or "-",
            "event": event,
            "attrs": _mask_value(attrs),
        }
        # 请求内收集，便于响应/CLI 一次性取出；没有 bind 时静默跳过，不影响调用方
        bucket = _EVENTS.get()
        if bucket is not None:
            bucket.append(payload)
        if not self.enabled:
            return payload
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
        except Exception as exc:  # noqa: BLE001 - 观测失败不能影响主流程
            logger.warning("observability_write_failed", extra={"extra_fields": {"err": str(exc)[:160]}})
        return payload

    def read(self, limit: int = 500) -> list[dict]:
        """倒序读最近 limit 条；坏行跳过（文件可能被人工编辑/截断）。"""
        if not self.path.exists():
            return []
        out: list[dict] = []
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict) and item.get("schema") == OBS_SCHEMA:
                out.append(item)
                if len(out) >= limit:
                    break
        return out

    def alert(self, name: str, value: float, *, request_id: str = "", **attrs: Any) -> dict | None:
        """超过阈值才记事件；返回 None 表示没超（调用方无需关心）。"""
        threshold = float(self.alerts.get(name, float("inf")))
        if value < threshold:
            return None
        return self.emit(
            "alert", request_id=request_id, alert=name, value=round(value, 4),
            threshold=threshold, **attrs,
        )

    def degrade(self, reason: str, *, fallback: str, request_id: str = "", **attrs: Any) -> dict:
        """所有降级必须走这里，方便 `cli obs-report` 一网打尽。"""
        event = self.emit(
            "degrade", request_id=request_id, reason=reason[:300],
            fallback=fallback, **attrs,
        )
        # 降级是否告警由开关控制：默认告警，但观测配置关掉时不产生 alert
        if self.degrade_alert:
            self.emit("alert", request_id=request_id, alert="degrade", value=1.0,
                      threshold=1.0, reason=reason[:300])
        return event


def bind_events() -> tuple[list[dict], Any]:
    """在请求开始时绑定一个事件收集器，返回 (events, reset_token)。"""
    events: list[dict] = []
    token = _EVENTS.set(events)
    return events, token


def reset_events(token: Any) -> None:
    _EVENTS.reset(token)


def current_events() -> list[dict]:
    return _EVENTS.get() or []


def emit(event: str, **attrs: Any) -> dict | None:
    """从 ContextVar 取当前请求的服务；没装配观测时静默无操作。"""
    service = _current_obs.get()
    if service is None:
        return None
    return service.emit(event, **attrs)


def bind_service(service: Any) -> Any:
    return _current_obs.set(service)


def reset_service(token: Any) -> None:
    _current_obs.reset(token)


def alert(name: str, value: float, *, request_id: str = "", **attrs: Any) -> dict | None:
    """告警入口：没装配观测服务时静默无操作。"""
    service = _current_obs.get()
    if service is None:
        return None
    return service.alert(name, value, request_id=request_id, **attrs)


def degrade(reason: str, *, fallback: str, **attrs: Any) -> dict | None:
    """业务侧统一入口：没装配观测服务时静默无操作，绝不抛异常打断主流程。"""
    service = _current_obs.get()
    if service is None:
        return None
    return service.degrade(reason, fallback=fallback, **attrs)


# ------------------------------------------------------------------ 聚合
def percentile(values: list[float], q: float) -> float:
    """最近秩法；与 scripts/chunk_preview 同口径，手算可复核。"""
    import math

    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))]


def aggregate(events: list[dict]) -> dict:
    """把事件流聚合成一份可打印的报告数据（纯函数，CLI 与测试共用）。

    口径注意：端到端耗时只取 `request` 事件，检索耗时只取 `retrieval` 事件，
    不能把所有带 elapsed_ms 的事件混在一起算 p95——那会把「阶段耗时」当「请求耗时」。
    """
    by_event: dict[str, int] = {}
    alerts: list[dict] = []
    degrades: list[dict] = []
    latencies: list[float] = []
    retrieval_latencies: list[float] = []
    token_totals: list[float] = []
    retrievals: list[dict] = []
    by_request: dict[str, dict] = {}
    for item in events:
        name = str(item.get("event", ""))
        attrs = item.get("attrs") or {}
        rid = str(item.get("request_id", "-"))
        by_event[name] = by_event.get(name, 0) + 1
        bucket = by_request.setdefault(rid, {
            "events": 0, "alerts": 0, "degrades": [],
            "path": "", "status": 0, "tokens_total": 0.0,
        })
        bucket["events"] += 1
        if name == "alert":
            alerts.append({"request_id": rid, **attrs})
            bucket["alerts"] += 1
        if name == "degrade":
            degrades.append({"request_id": rid, **attrs})
            bucket["degrades"].append(str(attrs.get("reason", "")))
        if name == "request":
            bucket["path"] = str(attrs.get("path", ""))
            status = attrs.get("status", 0)
            bucket["status"] = status if isinstance(status, int) else 0
            if isinstance(attrs.get("elapsed_ms"), (int, float)):
                latencies.append(float(attrs["elapsed_ms"]))
        if name == "retrieval":
            retrievals.append({
                "request_id": rid,
                "mode": str(attrs.get("mode", "")),
                "dense_hits": attrs.get("dense_hits", 0),
                "sparse_hits": attrs.get("sparse_hits", 0),
                "hits": attrs.get("hits", 0),
                "candidates": attrs.get("candidates", 0),
                "top_rerank_score": attrs.get("top_rerank_score", 0),
                "gate_threshold": attrs.get("gate_threshold", 0),
                "adaptive_recall": bool(attrs.get("adaptive_recall", False)),
                "elapsed_ms": attrs.get("elapsed_ms", 0),
            })
            if isinstance(attrs.get("elapsed_ms"), (int, float)):
                retrieval_latencies.append(float(attrs["elapsed_ms"]))
        if name == "generation" and isinstance(attrs.get("tokens_total"), (int, float)):
            token_totals.append(float(attrs["tokens_total"]))
            bucket["tokens_total"] += float(attrs["tokens_total"])

    def _stats(values: list[float]) -> dict:
        return {
            "p50": round(percentile(values, 0.5), 1),
            "p95": round(percentile(values, 0.95), 1),
            "max": round(max(values), 1) if values else 0.0,
            "n": len(values),
        }

    return {
        "schema": OBS_SCHEMA,
        "events": len(events),
        "by_event": by_event,
        "latency_ms": _stats(latencies),
        "retrieval_ms": _stats(retrieval_latencies),
        "tokens_total": round(sum(token_totals), 1),
        "retrievals": retrievals,
        "alerts": alerts,
        "degrades": degrades,
        # 只列有告警/降级的请求：这是排查 bad case 的入口
        "bad_cases": [
            {"request_id": rid, **v} for rid, v in by_request.items()
            if v["alerts"] or v["degrades"]
        ],
    }


def format_report(report: dict, limit: int = 20) -> list[str]:
    lines = [
        "=== Literag 可观测性报告 ===",
        f"  事件 {report['events']} 条｜schema {OBS_SCHEMA}",
    ]
    for name, count in sorted(report["by_event"].items()):
        lines.append(f"  {name:14s} {count}")
    lat = report["latency_ms"]
    ret = report["retrieval_ms"]
    lines.append(
        f"  端到端 n={lat['n']}｜p50 {lat['p50']:.1f}ms / p95 {lat['p95']:.1f}ms / max {lat['max']:.1f}ms"
    )
    lines.append(
        f"  检索   n={ret['n']}｜p50 {ret['p50']:.1f}ms / p95 {ret['p95']:.1f}ms / max {ret['max']:.1f}ms"
    )
    lines.append(f"  LLM tokens 合计 {report['tokens_total']:.0f}")
    lines.append(f"  告警 {len(report['alerts'])} 条｜降级 {len(report['degrades'])} 条")
    for item in (report["retrievals"] or [])[:limit]:
        lines.append(
            f"  · {item['request_id']} [{item['mode']}] "
            f"dense {item['dense_hits']} / sparse {item['sparse_hits']} / 入选 {item['hits']}，"
            f"top {item['top_rerank_score']} 门控 {item['gate_threshold']}"
            + ("；自适应补召回" if item["adaptive_recall"] else "")
        )
    for item in (report["bad_cases"] or [])[:limit]:
        where = f" {item['path']}" if item.get("path") else ""
        status = f" status={item['status']}" if item.get("status") else ""
        lines.append(
            f"  - {item['request_id']}{where}{status}：告警 {item['alerts']} 条"
            + ("；" + "、".join(item["degrades"][:3]) if item["degrades"] else "")
        )
    if not report["bad_cases"]:
        lines.append("  没有带告警/降级的请求")
    return lines


__all__ = [
    "OBS_SCHEMA",
    "DEFAULT_ALERTS",
    "ObservabilityService",
    "token_usage",
    "bind_tokens",
    "reset_tokens",
    "add_tokens",
    "current_tokens",
    "bind_events",
    "reset_events",
    "current_events",
    "emit",
    "bind_service",
    "reset_service",
    "alert",
    "degrade",
    "aggregate",
    "format_report",
    "percentile",
]
