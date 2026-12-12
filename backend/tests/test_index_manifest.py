"""索引配置快照：漂移只告警，不删数据；兼容旧索引。"""
from __future__ import annotations

from types import SimpleNamespace

from app.pipelines.index_manifest import (
    INDEX_CONFIG_VERSION,
    build_index_manifest,
    compare_manifest,
)


def _settings(**overrides):
    base = {
        "EMBED_DIM": 1024, "QDRANT_MODE": "local",
        "TOP_K_DENSE": 30, "TOP_K_SPARSE": 30, "RRF_K": 60, "RERANK_TOP_K": 6,
        "EVIDENCE_TOKEN_BUDGET": 3200, "EVIDENCE_CONFIDENCE_GATE": 0.1,
        "ADAPTIVE_RECALL_ENABLED": True, "ADAPTIVE_RECALL_MIN_EVIDENCE": 2,
        "ADAPTIVE_RECALL_SCORE_THRESHOLD": 0.2, "ADAPTIVE_RECALL_DEPTH_FACTOR": 2,
        "FEEDBACK_SIGNAL_ENABLED": True, "FEEDBACK_SIGNAL_WINDOW_DAYS": 30,
        "FEEDBACK_SIGNAL_MIN_SUPPORT": 2, "FEEDBACK_SIGNAL_MAX_TERMS": 3,
        "MAXSIM_RERANK_ENABLED": True, "MAXSIM_BLEND_WEIGHT": 0.15,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_manifest_is_deterministic_and_versioned():
    a = build_index_manifest(_settings(), "hash::1024")
    b = build_index_manifest(_settings(), "hash::1024")
    assert a == b
    assert a["version"] == INDEX_CONFIG_VERSION
    assert a["identity"] == "hash::1024"


def test_missing_manifest_reports_missing_not_ok():
    result = compare_manifest(None, build_index_manifest(_settings()))
    assert result["status"] == "missing"
    assert result["ok"] is False


def test_version_mismatch_short_circuits():
    old = build_index_manifest(_settings())
    old["version"] = INDEX_CONFIG_VERSION - 1
    result = compare_manifest(old, build_index_manifest(_settings()))
    assert result["status"] == "version_mismatch"
    assert result["changed"] == {}


def test_config_drift_lists_only_changed_keys():
    old = build_index_manifest(_settings(), "hash::1024")
    current = build_index_manifest(_settings(RERANK_TOP_K=10, MAXSIM_BLEND_WEIGHT=0.4), "hash::1024")
    result = compare_manifest(old, current)
    assert result["status"] == "drift"
    assert set(result["changed"]) == {"RERANK_TOP_K", "MAXSIM_BLEND_WEIGHT"}
    assert result["changed"]["RERANK_TOP_K"] == {"stored": 6, "current": 10}


def test_identity_drift_is_reported_separately():
    old = build_index_manifest(_settings(), "hash::1024")
    current = build_index_manifest(_settings(), "bge_m3:BAAI/bge-m3:1024")
    result = compare_manifest(old, current)
    assert result["status"] == "drift"
    assert "identity" in result["changed"]
