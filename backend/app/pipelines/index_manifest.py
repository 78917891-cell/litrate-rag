"""索引配置自描述（借鉴 RAGatouille 的 from_index：配置随索引一起持久化）。

目前 Qdrant 里只存了 embedding identity，能防「同维度换模型」却防不住
「检索参数换了但索引还在按旧口径解释」。这里把影响检索结果的关键配置写成
一个版本化快照，随索引落盘，加载时对比；配置漂移只告警，不删数据——
这和 embedding 身份变化时重建集合是两回事。
"""
from __future__ import annotations

INDEX_CONFIG_VERSION = 1

# 只登记会改变检索结果的配置；缓存 / 日志 / UI 参数不进快照
TRACKED_KEYS = (
    "EMBED_DIM", "QDRANT_MODE",
    "TOP_K_DENSE", "TOP_K_SPARSE", "RRF_K", "RERANK_TOP_K",
    "EVIDENCE_TOKEN_BUDGET", "EVIDENCE_CONFIDENCE_GATE",
    "ADAPTIVE_RECALL_ENABLED", "ADAPTIVE_RECALL_MIN_EVIDENCE",
    "ADAPTIVE_RECALL_SCORE_THRESHOLD", "ADAPTIVE_RECALL_DEPTH_FACTOR",
    "FEEDBACK_SIGNAL_ENABLED", "FEEDBACK_SIGNAL_WINDOW_DAYS",
    "FEEDBACK_SIGNAL_MIN_SUPPORT", "FEEDBACK_SIGNAL_MAX_TERMS",
    "MAXSIM_RERANK_ENABLED", "MAXSIM_BLEND_WEIGHT",
)


def build_index_manifest(settings, identity: str | None = None) -> dict:
    values = {key: getattr(settings, key, None) for key in TRACKED_KEYS}
    return {
        "version": INDEX_CONFIG_VERSION,
        "identity": identity or "",
        "values": values,
    }


def compare_manifest(stored: dict | None, current: dict) -> dict:
    """返回可写进 health/CLI 的对比结果；不修改任何输入。"""
    if not stored:
        return {
            "status": "missing",
            "ok": False,
            "changed": {},
            "stored_version": None,
            "current_version": current.get("version"),
        }
    stored_version = stored.get("version")
    if stored_version != current.get("version"):
        return {
            "status": "version_mismatch",
            "ok": False,
            "changed": {},
            "stored_version": stored_version,
            "current_version": current.get("version"),
        }
    old_values = stored.get("values") or {}
    new_values = current.get("values") or {}
    changed = {
        key: {"stored": old_values.get(key), "current": new_values.get(key)}
        for key in sorted(set(old_values) | set(new_values))
        if old_values.get(key) != new_values.get(key)
    }
    identity_changed = bool(current.get("identity")) and stored.get("identity") not in (
        None, "", current.get("identity")
    )
    if identity_changed:
        changed["identity"] = {
            "stored": stored.get("identity"), "current": current.get("identity"),
        }
    return {
        "status": "ok" if not changed else "drift",
        "ok": not changed,
        "changed": changed,
        "stored_version": stored_version,
        "current_version": current.get("version"),
    }


__all__ = ["INDEX_CONFIG_VERSION", "TRACKED_KEYS", "build_index_manifest", "compare_manifest"]
