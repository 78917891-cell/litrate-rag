"""并发压测：多用户同时打 RAG pipeline，检查隔离性、重试、token 预算与降级。

**这不是验收指标**。它回答的是“高并发下链路会不会串味/雪崩”，
不是“Recall 够不够高”。质量门槛看 `retrieval_gate.py`，功能验收看 `verify.py`。

为什么直接调 GenerationService 而不是起服务打 HTTP：
- 少一层 TestClient/网络，测到的是真正的并发瓶颈（ContextVar、SQLite、Qdrant）；
- 每个 worker 自己 bind request_id / 事件桶 / token 累加器，能直接验证「请求间不串扰」，
  这正是高并发下最容易出、又最难在顺序测试里复现的 bug。

覆盖四件事：
1. 限流：如实报告——本项目**没有请求级限流**，上游 429 由 retry + 降级处理；
   （没实现就写没实现，不拿“没崩”冒充“限流生效”）
2. 重试：并发跑 with_retry 探针，第一次/第二次 429 后成功，统计最终成功率；
3. token 预算：逐请求核对 evidence_budget / evidence_tokens，看是否随并发漂移；
4. 降级：--chaos 注入部分请求 429，断言只有被注入的请求 degraded，其余不受污染。

用法（仓库任意目录）：
    python backend/scripts/stress_test.py
    python backend/scripts/stress_test.py --requests 120 --concurrency 16 --chaos 0.25
    python backend/scripts/stress_test.py --out ../data/stress_report.json

退出码：0 = 无未预期异常且隔离性检查通过；1 = 出现未预期异常或串扰；2 = 环境错误。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.errors import UpstreamError  # noqa: E402
from app.core.logging import request_id_var  # noqa: E402
from app.core.observability import (  # noqa: E402
    ObservabilityService,
    aggregate,
    bind_events,
    bind_service,
    bind_tokens,
    current_events,
    current_tokens,
    percentile,
    reset_events,
    reset_service,
    reset_tokens,
)
from app.core.retry import RetryPolicy, with_retry  # noqa: E402
from app.domain.entities import Chunk  # noqa: E402
from app.schemas.chat import ChatRequest  # noqa: E402

STRESS_SCHEMA = "literag.stress.v1"

QUESTIONS = [
    "What method does the paper use?",
    "这篇论文的核心创新点是什么？",
    "How is cross-attention used to fuse features?",
    "表 1 里的指标是多少？",
    "Compare the results across papers.",
    "What dataset was used for evaluation?",
    "这篇论文的局限性是什么？",
    "Figure 3 说明了什么？",
]


def _isolated_settings(data_dir: str | None) -> Settings:
    """压测只允许落在临时目录：绝不污染线上 data/ 与数字收据。"""
    root = data_dir or tempfile.mkdtemp(prefix="literag-stress-")
    os.environ["APP_ENV"] = "test"
    os.environ["DATA_DIR"] = root
    os.environ["QDRANT_MODE"] = "memory"
    os.environ["EMBED_PROVIDER"] = "hash"
    os.environ["RERANK_PROVIDER"] = "none"
    os.environ["LLM_PROVIDER"] = "stub"
    os.environ["OBS_ENABLED"] = "1"
    get_settings.cache_clear()
    return get_settings()


def _seed(container, papers: int, chunks: int) -> int:
    """造可检索的假论文：只要 BM25 能命中，就够压检索+生成链路。"""
    all_pairs: list[tuple[str, str, str]] = []
    for p in range(papers):
        pid = f"stress-{p:04d}"
        container.papers.create(pid, f"Stress Paper {p}", "", f"stress-hash-{p}")
        container.papers.update(
            pid, status="ready", title=f"Stress Paper {p}",
            abstract="We study adapters, cross-attention and feature fusion for evaluation.",
            page_count=2,
        )
        items = [
            Chunk(
                chunk_id=f"{pid}-c{i:03d}", paper_id=pid, page=1,
                section_path="3. Method",
                text=(
                    f"Paper {p} uses cross-attention to fuse features in block {i}; "
                    f"the adapter improves accuracy by {p % 7 + 1}.{i % 9} points "
                    "on the evaluation dataset."
                ),
            )
            for i in range(chunks)
        ]
        container.papers.replace_chunks(pid, items)
        all_pairs.extend((c.chunk_id, c.text, pid) for c in items)
    container.bm25.rebuild(all_pairs)
    return len(all_pairs)


async def _worker(
    idx: int,
    question: str,
    service,
    container: ObservabilityService,
    sem: asyncio.Semaphore,
) -> dict[str, Any]:
    rid = uuid.uuid4().hex
    rid_token = request_id_var.set(rid)
    events_token = tokens_token = service_token = None
    started = time.perf_counter()
    try:
        async with sem:
            events_token = bind_events()[1]
            tokens_token = bind_tokens()[1]
            service_token = bind_service(container)
            try:
                resp = await service.answer(ChatRequest(question=question))
                elapsed = int((time.perf_counter() - started) * 1000)
                mine = current_events()
                tokens = current_tokens()
                return {
                    "index": idx,
                    "request_id": rid,
                    "ok": True,
                    "elapsed_ms": elapsed,
                    "degraded": bool(resp.degraded),
                    "refused": bool(resp.refused),
                    "question": question,
                    "evidence_budget": getattr(resp.trace, "evidence_budget", 0) if resp.trace else 0,
                    "evidence_tokens": getattr(resp.trace, "evidence_tokens", 0) if resp.trace else 0,
                    "answer_chars": len(resp.answer or ""),
                    "event_ids": [e["request_id"] for e in mine],
                    "event_names": [e["event"] for e in mine],
                    "tokens": tokens,
                }
            finally:
                if service_token is not None:
                    reset_service(service_token)
                if tokens_token is not None:
                    reset_tokens(tokens_token)
                if events_token is not None:
                    reset_events(events_token)
    except Exception as exc:  # noqa: BLE001 - 压测要如实记录异常，不吞
        return {
            "index": idx, "request_id": rid, "ok": False,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "error": f"{type(exc).__name__}: {str(exc)[:200]}",
        }
    finally:
        request_id_var.reset(rid_token)


async def _retry_probe(total: int, concurrency: int) -> dict[str, Any]:
    """并发跑 retry：每个探针前两次 429，第三次成功。"""

    async def one(_i: int) -> dict[str, Any]:
        attempts = 0

        async def flaky() -> str:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise UpstreamError("probe 429", details={"status_code": 429})
            return "ok"

        policy = RetryPolicy(max_attempts=4, base_delay=0.001, max_delay=0.003)
        try:
            value = await with_retry(flaky, policy)
            return {"ok": value == "ok", "attempts": attempts}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "attempts": attempts, "error": type(exc).__name__}

    sem = asyncio.Semaphore(concurrency)

    async def guarded(i: int) -> dict[str, Any]:
        async with sem:
            return await one(i)

    results = await asyncio.gather(*(guarded(i) for i in range(total)))
    return {
        "total": total,
        "succeeded": sum(1 for r in results if r["ok"]),
        "attempts_histogram": dict(Counter(r["attempts"] for r in results)),
        "note": "每次探针前两次抛 429、第三次成功；成功数应等于 total",
    }


def _stats(values: list[float]) -> dict[str, float]:
    return {
        "p50": round(percentile(values, 0.5), 1),
        "p95": round(percentile(values, 0.95), 1),
        "max": round(max(values), 1) if values else 0.0,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Literag 并发压测（非验收指标）")
    parser.add_argument("--requests", type=int, default=60, help="总请求数")
    parser.add_argument("--concurrency", type=int, default=8, help="同时并发数")
    parser.add_argument("--chaos", type=float, default=0.25,
                        help="注入 429 的请求比例（0~1），用于验证降级隔离")
    parser.add_argument("--papers", type=int, default=8, help="合成论文数")
    parser.add_argument("--chunks-per-paper", type=int, default=30, help="每篇论文分块数")
    parser.add_argument("--data-dir", default="", help="隔离数据目录，留空自动建临时目录")
    parser.add_argument("--out", default="", help="报告 JSON 路径")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.requests <= 0 or args.concurrency <= 0:
        print("requests / concurrency 必须为正整数")
        return 2
    if not 0.0 <= args.chaos < 1.0:
        print("chaos 必须在 [0, 1) 之间")
        return 2

    settings = _isolated_settings(args.data_dir or None)
    settings.ensure_dirs()
    from app.services.container import build_container
    from app.services.generation import GenerationService

    container = build_container(settings)
    try:
        n_chunks = _seed(container, args.papers, args.chunks_per_paper)
        service = GenerationService(container)

        # 预先决定哪些 request_id 会被注入故障：worker 要先拿到 rid 才能判断，
        # 所以这里改成「按序号注入」——worker 的 idx 落在 doomed_idx 里就抛。
        doomed_idx = {
            i for i in range(args.requests)
            if args.chaos > 0 and i % max(1, int(1 / args.chaos)) == 0
        }
        attempts: Counter = Counter()

        async def fake_chat(_messages, *, json_mode: bool = False, **_kwargs):
            from app.adapters.llm import LLMResult
            # 用 idx 定位：rid 由 worker 生成，这里拿不到；改由 worker 在调用前设置
            # 一个 task-local 标记（见 _worker 的 stress_doomed context）。
            if _DOOMED.get() and not _ALLOWED.get():
                attempts["chaos"] += 1
                raise UpstreamError("chaos injected 429", details={"status_code": 429})
            text = ('{"sufficient": true, "reason": "stress ok"}'
                    if json_mode else "Stress answer based on provided evidence [E1].")
            return LLMResult(
                text=text, model="stress-fake", provider="stress", elapsed_ms=1,
                usage={"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
            )

        container.llm.chat = fake_chat  # type: ignore[assignment]
        container.llm.is_stub = False
        container.llm.model = "stress-fake"

        questions = [QUESTIONS[i % len(QUESTIONS)] for i in range(args.requests)]

        async def run() -> list[dict[str, Any]]:
            sem = asyncio.Semaphore(args.concurrency)
            tasks = []
            for i, question in enumerate(questions):
                async def one(i=i, question=question) -> dict[str, Any]:
                    # 覆盖 worker 内部的 bind：把「本次是否被注入」放进 task-local
                    token = _DOOMED.set(i in doomed_idx)
                    allow = _ALLOWED.set(False)
                    try:
                        return await _worker_marked(i, question, service, container.obs, sem)
                    finally:
                        _ALLOWED.reset(allow)
                        _DOOMED.reset(token)
                tasks.append(asyncio.create_task(one()))
            return await asyncio.gather(*tasks)

        wall_start = time.perf_counter()
        results = asyncio.run(run())
        wall = time.perf_counter() - wall_start
        retry = asyncio.run(_retry_probe(min(40, args.requests), args.concurrency))

        ok = [r for r in results if r["ok"]]
        errors = [r for r in results if not r["ok"]]
        latencies = [r["elapsed_ms"] for r in ok]
        event_rows = container.obs.read(limit=max(2000, args.requests * 20))
        obs_report = aggregate(event_rows)

        # 隔离性：每个 worker 的 events 必须全是它自己的 request_id，
        # token 累加器也必须等于该请求 generation 事件里的 tokens_total。
        leaked = sum(
            1 for r in ok if any(rid != r["request_id"] for rid in r["event_ids"])
        )
        token_leaked = 0
        for r in ok:
            gen = [
                e for e in event_rows
                if e["event"] == "generation" and e["request_id"] == r["request_id"]
            ]
            if not gen:
                token_leaked += 1
                continue
            if len(gen) == 1 and abs(gen[-1]["attrs"].get("tokens_total", 0)
                                     - r["tokens"]["tokens_total"]) > 0.01:
                token_leaked += 1

        degraded_expected = len(doomed_idx)
        degraded_indices = {r["index"] for r in ok if r["degraded"]}
        degraded_actual = len(degraded_indices)
        # 有些被注入的请求会走免检索/拒答，根本没调用生成模型，因此观测值可以小于注入值；
        # 真正不能接受的是「没注入的请求被污染」。判据用集合差，不用数量相等。
        unexpected_degraded = sorted(degraded_indices - doomed_idx)
        degraded_match = not unexpected_degraded
        budgets = {r["evidence_budget"] for r in ok}
        over_budget = sum(
            1 for r in ok if r["evidence_budget"] and r["evidence_tokens"] > r["evidence_budget"]
        )

        report = {
            "schema": STRESS_SCHEMA,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "config": {
                "requests": args.requests, "concurrency": args.concurrency,
                "chaos": args.chaos, "seeded_chunks": n_chunks,
                "data_dir": str(settings.DATA_DIR),
            },
            "load": {
                "ok": len(ok), "errors": len(errors),
                "error_rate": round(len(errors) / args.requests, 4),
                "wall_seconds": round(wall, 2),
                "throughput_rps": round(args.requests / wall, 2) if wall else 0.0,
                "latency_ms": _stats(latencies),
                "error_samples": [r.get("error", "") for r in errors[:5]],
            },
            "retry": retry,
            "rate_limit": {
                "request_level_limiter": False,
                "note": (
                    "本项目没有请求级限流中间件；上游 429 由 LLM 适配器的指数退避重试"
                    " + generation 的证据摘录降级处理。这里不把「没崩」冒充「限流生效」。"
                ),
            },
            "token_budget": {
                "distinct_budgets": sorted(budgets),
                "evidence_tokens": _stats([float(r["evidence_tokens"]) for r in ok]),
                "over_budget_requests": over_budget,
                "note": "预算截断后会追加一条系统提示，故少量超出属预期；关注是否随并发漂移",
            },
            "degradation": {
                "injected": degraded_expected, "observed": degraded_actual,
                "unexpected_degraded_indices": unexpected_degraded,
                "matched": degraded_match, "chaos_attempts": dict(attempts),
                "reasons": dict(Counter(
                    e["attrs"].get("reason", "") for e in event_rows
                    if e["event"] == "degrade"
                )),
            },
            "observability": {
                "by_event": obs_report["by_event"],
                "end_to_end_ms": obs_report["latency_ms"],
                "alerts": len(obs_report["alerts"]),
            },
            "isolation": {
                "event_request_id_leaks": leaked,
                "token_accumulator_leaks": token_leaked,
                "passed": leaked == 0 and token_leaked == 0,
            },
            "verdict": {
                "stress_only_not_acceptance": True,
                "passed": not errors and degraded_match and leaked == 0 and token_leaked == 0,
                "notes": [
                    "压测结果不是质量验收指标； Recall / 忠实度请看 retrieval_gate.py 与 evaluate.py",
                    "默认使用 hash embedding / 内存 Qdrant / fake LLM，测的是链路并发不是模型能力",
                ],
            },
        }

        out = Path(args.out) if args.out else settings.DATA_DIR / "stress_report.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print("=== Literag 并发压测（非验收指标）===")
        print(f"  请求 {len(ok)} 成功 / {len(errors)} 失败｜并发 {args.concurrency}｜"
              f"{wall:.2f}s｜{report['load']['throughput_rps']} rps")
        lat = report["load"]["latency_ms"]
        print(f"  耗时 p50 {lat['p50']}ms / p95 {lat['p95']}ms / max {lat['max']}ms")
        print(f"  重试探针 {retry['succeeded']}/{retry['total']} 成功"
              f"（429→成功，并发下验证退避不串扰）")
        print(f"  降级 注入 {degraded_expected} / 观测 {degraded_actual}｜"
              f"越界降级 {len(unexpected_degraded)}｜"
              f"事件串扰 {leaked}｜token 串扰 {token_leaked}")
        print(f"  请求级限流：未实现（上游 429 走重试 + 降级，见报告）")
        print(f"  报告：{out}")
        return 0 if report["verdict"]["passed"] else 1
    finally:
        container.close()


# 由 worker 在 task 内设置，fake LLM 据此决定是否注入故障。
# 不用共享 dict 按 request_id 判断：那个入口拿不到 worker 生成的 rid。
from contextvars import ContextVar  # noqa: E402

_DOOMED: ContextVar[bool] = ContextVar("stress_doomed", default=False)
_ALLOWED: ContextVar[bool] = ContextVar("stress_allowed", default=True)


async def _worker_marked(idx, question, service, container, sem) -> dict[str, Any]:
    """与 _worker 相同，但保留 _DOOMED 上下文供 fake LLM 读取。"""
    return await _worker(idx, question, service, container, sem)


if __name__ == "__main__":
    raise SystemExit(main())
