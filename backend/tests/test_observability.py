"""链路可观测性：事件格式、脱敏、告警、聚合口径与接口埋点（OBS-1）。

口径护栏集中在纯函数上；接口测试只验证「确实埋到了」，不复制业务逻辑。
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.core.observability import (
    OBS_SCHEMA,
    ObservabilityService,
    aggregate,
    format_report,
    percentile,
    token_usage,
)
from app.main import create_app


def test_token_usage_normalizes_aliases():
    assert token_usage({
        "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 99,
    }) == {"prompt_tokens": 10.0, "completion_tokens": 5.0, "tokens_total": 99.0}
    # 有些端点只给 input/output，没有 total：要自己补出来
    got = token_usage({"input_tokens": 3, "output_tokens": 4})
    assert got["tokens_total"] == 7.0
    assert token_usage(None)["tokens_total"] == 0.0
    # 脏值不能把聚合算崩
    assert token_usage({"prompt_tokens": "oops", "completion_tokens": None})["tokens_total"] == 0.0


def test_emit_writes_jsonl_and_masks_secrets(tmp_path):
    path = tmp_path / "obs.jsonl"
    service = ObservabilityService(path=path)
    service.emit("generation", tokens_total=12, api_key="sk-abcdefghijklmnop")

    rows = service.read()
    assert len(rows) == 1
    row = rows[0]
    assert row["schema"] == OBS_SCHEMA
    assert row["event"] == "generation"
    assert row["attrs"]["api_key"] == "***"
    assert row["attrs"]["tokens_total"] == 12
    assert row["request_id"] == "-"
    # 一行一条，可被普通日志工具直接 tail / jq
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_emit_failure_never_raises(tmp_path):
    # path 指向目录，open 必然失败；观测故障不能影响主流程
    service = ObservabilityService(path=tmp_path)
    event = service.emit("generation", tokens_total=1)
    assert event["event"] == "generation"
    assert service.read() == []


def test_disabled_service_still_collects_request_bucket(tmp_path):
    service = ObservabilityService(path=tmp_path / "off.jsonl", enabled=False)
    service.emit("retrieval", hits=3)
    assert service.read() == []  # 不落盘
    assert not (tmp_path / "off.jsonl").exists()


def test_read_skips_corrupt_lines(tmp_path):
    path = tmp_path / "obs.jsonl"
    good = {"schema": OBS_SCHEMA, "event": "retrieval", "attrs": {"hits": 2}}
    path.write_text(
        "{not json}\n" + json.dumps(good) + "\n"
        + json.dumps({"event": "other", "schema": "different"}) + "\n",
        encoding="utf-8",
    )
    assert ObservabilityService(path=path).read() == [good]


def test_alert_threshold_and_degrade_switch(tmp_path):
    service = ObservabilityService(
        path=tmp_path / "a.jsonl", alerts={"slow_ms": 100.0}
    )
    assert service.alert("slow_ms", 99.0) is None
    alerted = service.alert("slow_ms", 120.0)
    assert alerted is not None
    assert alerted["attrs"]["alert"] == "slow_ms"
    assert alerted["attrs"]["threshold"] == 100.0
    # 未配置的告警名不能误触发（阈值视为无限大）
    assert service.alert("unknown_alert", 10_000.0) is None

    quiet = ObservabilityService(path=tmp_path / "q.jsonl", degrade_alert=False)
    quiet.degrade("llm_rewrite_failed", fallback="original_question")
    assert [e["event"] for e in quiet.read()] == ["degrade"]

    loud = ObservabilityService(path=tmp_path / "l.jsonl")
    loud.degrade("llm_rewrite_failed", fallback="original_question")
    assert {e["event"] for e in loud.read()} == {"degrade", "alert"}


def test_percentile_nearest_rank():
    assert percentile([1, 2, 3, 4], 0.5) == 2
    assert percentile([1, 2, 3, 4], 0.95) == 4
    assert percentile([], 0.95) == 0.0


def test_aggregate_keeps_request_and_retrieval_latency_apart():
    events = [
        {"event": "request", "request_id": "r1",
         "attrs": {"path": "/api/v1/chat/query", "status": 200, "elapsed_ms": 100}},
        {"event": "retrieval", "request_id": "r1",
         "attrs": {"dense_hits": 5, "sparse_hits": 3, "hits": 2, "candidates": 4,
                   "top_rerank_score": 0.9, "gate_threshold": 0.5,
                   "adaptive_recall": True, "elapsed_ms": 40}},
        {"event": "generation", "request_id": "r1",
         "attrs": {"tokens_total": 123, "elapsed_ms": 90}},
        {"event": "degrade", "request_id": "r1",
         "attrs": {"reason": "llm_rewrite_failed", "fallback": "original_question"}},
        {"event": "alert", "request_id": "r1",
         "attrs": {"alert": "degrade", "value": 1.0}},
    ]
    report = aggregate(events)
    # 端到端 p95 只数 request 事件，不能把 retrieval 的 40ms 混进来
    assert report["latency_ms"]["n"] == 1
    assert report["latency_ms"]["p50"] == 100
    assert report["retrieval_ms"]["n"] == 1
    assert report["retrieval_ms"]["p50"] == 40
    assert report["tokens_total"] == 123
    assert report["retrievals"][0]["dense_hits"] == 5
    case = report["bad_cases"][0]
    assert case["request_id"] == "r1"
    assert case["path"] == "/api/v1/chat/query"
    assert case["tokens_total"] == 123
    assert case["degrades"] == ["llm_rewrite_failed"]

    text = "\n".join(format_report(report))
    assert "端到端" in text and "检索" in text
    assert "/api/v1/chat/query" in text


class TestAPIObservability:
    def test_chat_request_emits_retrieval_generation_and_request(self):
        with TestClient(create_app()) as client:
            res = client.post(
                "/api/v1/chat/query",
                json={"question": "这篇论文用了什么方法？"},
            )
            assert res.status_code == 200
            assert "X-Observability-Event-Count" in res.headers
            assert int(res.headers["X-Observability-Event-Count"]) > 0
            rid = res.headers["X-Request-ID"]
            events = client.app.state.container.obs.read(limit=200)

        # 同一测试会话的数据目录被所有接口测试共用，必须按 request_id 圈定本次请求
        mine = [e for e in events if e["request_id"] == rid]
        names = {e["event"] for e in mine}
        assert {"request", "retrieval", "generation"} <= names

        retrieval = [e for e in mine if e["event"] == "retrieval"][-1]
        attrs = retrieval["attrs"]
        assert "dense_hits" in attrs and "sparse_hits" in attrs
        assert isinstance(attrs["rerank_scores"], list)
        assert "gate_threshold" in attrs
        assert "elapsed_ms" in attrs

        generation = [e for e in mine if e["event"] == "generation"][-1]
        gattrs = generation["attrs"]
        assert {"tokens_total", "prompt_tokens", "completion_tokens"} <= set(gattrs)
        assert gattrs["degraded"] is True  # 测试环境用 stub LLM，必须如实标记

        request = [e for e in mine if e["event"] == "request"][-1]
        assert request["attrs"]["path"] == "/api/v1/chat/query"
        assert request["attrs"]["status"] == 200

    def test_bad_case_report_from_real_events(self):
        with TestClient(create_app()) as client:
            client.post("/api/v1/chat/query", json={"question": "核心贡献是什么？"})
            events = client.app.state.container.obs.read(limit=200)
        report = aggregate(events)
        assert report["events"] == len(events)
        assert report["latency_ms"]["n"] >= 1
        # stub 降级必然进 bad case，报告要能把它指出来
        assert report["degrades"]
        assert report["bad_cases"]
