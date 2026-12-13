"""检索配置指纹：把「这次跑的是哪套生效参数」固化成稳定 hash（借鉴 ragvia 的 config-hash）。

ragvia 的 `POST /retrieval/config-hash` 把生效检索参数规范化后算稳定 hash，并回传
`effective_config`，让外部工具能「钉住」一次运行、跨环境比较行为。

**这个模块解决 Literag 的一个真实歧义**：第 38 轮加了命名配置预设（high_quality / fast /
debug），但预设只记**名字**。改 `.env` 里的 `RERANK_TOP_K` 而不改预设名，报告里仍然写着
`profile=high_quality`——于是「`EVAL_REPORT.md` 里全量 20 题的 Recall 1.000」与「dev 划分的
0.917」到底是不是同一口径，谁也说不清。有了指纹，两份报告能不能比，是可以机器判定的。

设计取舍（改之前先看完）：
1. **白名单，不是黑名单**。只把「会改变检索/生成结果」的参数纳入指纹。黑名单（排除路径、
   密钥、端口）看着省事，但将来新增一个 `LOG_LEVEL` 之类无关参数会自动进指纹，
   让指纹无谓漂移；白名单的代价是可能漏登记，所以配一条测试：
   凡是名字命中检索语义词根的配置项，必须在白名单里或在显式排除表里，漏了测试就红。
2. **`CACHE_ENABLED` 不进指纹**。缓存只决定「要不要重算」，命中与否不该改变质量口径；
   把它纳进来会让「开关缓存」被误判成「换了一套配置」。
3. **预设名进 `effective_config` 但不进 hash**。行为由参数决定，不由名字决定；
   同样参数下换个名字不该被判成不同口径。名字单独可查即可。
4. 浮点统一 `round(…, 6)` 再序列化，避免 `0.72` 与 `0.7200000000000001` 算出两个指纹。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.core.config import Settings

CONFIG_FINGERPRINT_SCHEMA = "literag.retrieval_config.v1"

# 每组一个分组件 hash：整体指纹变了，还能立刻看出是哪一组变了
CONFIG_GROUPS: dict[str, tuple[str, ...]] = {
    "retrieval": (
        "TOP_K_DENSE",
        "TOP_K_SPARSE",
        "RRF_K",
        "RERANK_TOP_K",
        "EVIDENCE_CONFIDENCE_GATE",
        "ADAPTIVE_RECALL_ENABLED",
        "ADAPTIVE_RECALL_MIN_EVIDENCE",
        "ADAPTIVE_RECALL_SCORE_THRESHOLD",
        "ADAPTIVE_RECALL_DEPTH_FACTOR",
        "MAXSIM_RERANK_ENABLED",
        "MAXSIM_BLEND_WEIGHT",
        "RETRIEVAL_MODE_ENABLED",
        "RETRIEVAL_QUICK_DEPTH_FACTOR",
        "L0_ROUTING_ENABLED",
        "L0_ROUTING_MAX_KEEP",
        "HYDE_ENABLED",
        "FEEDBACK_SIGNAL_ENABLED",
        "FEEDBACK_SIGNAL_WINDOW_DAYS",
        "FEEDBACK_SIGNAL_MIN_SUPPORT",
        "FEEDBACK_SIGNAL_MAX_TERMS",
    ),
    "evidence": (
        "EVIDENCE_TOKEN_BUDGET",
        "CONTEXT_COMPRESSION_ENABLED",
        "CONTEXT_COMPRESSION_MAX_SENTENCES",
        "EVIDENCE_GRADING_ENABLED",
        "REFUSAL_GATE_ENABLED",
        "CONTEXTUAL_SUMMARY_ENABLED",
        "CONTEXTUAL_SUMMARY_MAX_SENTENCES",
        "EVIDENCE_RELEVANCE_CUTOFF",
        "ANSWER_MAX_SOURCES",
        "EVIDENCE_SOURCE_TAGGING_ENABLED",
        "MAX_VLM_FIGURES_PER_ANSWER",
    ),
    "generation": (
        "AGENTIC_SUFFICIENCY_ENABLED",
        "FAITHFULNESS_CHECK_ENABLED",
        "REFLEXION_ENABLED",
        "CLAIM_CHECK_ENABLED",
        "TYPED_ANSWER_ENABLED",
        "NO_RETRIEVE_ENABLED",
    ),
    # 模型身份单独成组：换 embedding / reranker 会改变排序，换 LLM / VLM 会改变生成侧指标，
    # 两种情况下「两次跑分是否可比」的答案都是「不可比」，所以一并进指纹。
    # （向量侧的模型绑定另有 index_manifest 负责，那管的是「索引要不要重建」，不冲突。）
    "models": (
        "EMBED_MODEL",
        "EMBED_DIM",
        "RERANK_PROVIDER",
        "RERANK_MODEL",
        "LLM_MODEL",
        "VLM_MODEL",
    ),
}

# 名字命中这些词根、却又不在指纹里的参数，必须在下面登记理由，否则测试会红
SENSITIVE_STEMS: tuple[str, ...] = (
    "RETRIEVAL", "RERANK", "TOP_K", "EVIDENCE", "GRADING", "HYDE", "RRF",
    "MAXSIM", "ADAPTIVE", "CONTEXTUAL", "ANSWER_MAX", "CLAIM", "TYPED",
    "FAITHFUL", "REFLEXION", "AGENTIC", "MAX_VLM", "NO_RETRIEVE", "CONTEXT_COMPRESSION",
)

# 名字命中敏感词根、但**刻意不纳入**指纹的参数 → 理由。这份表就是「口径边界」的文档。
# 注意：只登记真的不纳入的项；已经在 CONFIG_GROUPS 里的不要再抄一遍。
NOT_FINGERPRINTED: dict[str, str] = {
    "CACHE_ENABLED": "缓存只决定要不要重算，命中与否不改变质量口径（见模块头第 2 条）",
    "MAX_VLM_FIGURES": "单次读图上限的旧参数，实际生效的是 MAX_VLM_FIGURES_PER_ANSWER",
    "RERANK_DEVICE": "只决定 reranker 跑在哪块硬件上，不改变排序结果",
    "EVIDENCE_CAPSULE_ENABLED": "证据胶囊是审计产物：开关它不改变检索结果与答案，只决定要不要留证",
    "EVIDENCE_CAPSULE_PERSIST": "同上，只决定胶囊落不落盘；胶囊自己会记录当时的 config_hash",
}


def _normalize(value: Any) -> Any:
    """值归一：浮点降到 6 位，其余原样（bool 必须先于 int 判断，否则 True 会变 1）。"""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    return str(value)


def _digest(payload: Any, size: int = 16) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:size]


def fingerprinted_names() -> list[str]:
    """所有进入指纹的参数名（保持组内声明顺序，便于人读）。"""
    return [name for group in CONFIG_GROUPS.values() for name in group]


def build_config_fingerprint(settings: Settings) -> dict:
    """算一份可直接进响应/报告/轨迹的配置指纹。纯函数、无 IO、结果可复现。"""
    effective: dict[str, dict[str, Any]] = {}
    for group, names in CONFIG_GROUPS.items():
        effective[group] = {
            name: _normalize(getattr(settings, name, None)) for name in names
        }

    components = {group: _digest(values, 12) for group, values in effective.items()}
    # 整体 hash 只看参数（不含 PROFILE 名字，见模块头第 3 条）
    overall = _digest(
        {"schema": CONFIG_FINGERPRINT_SCHEMA, "groups": effective, "components": components},
        16,
    )
    return {
        "schema": CONFIG_FINGERPRINT_SCHEMA,
        "hash": overall,
        "components": components,
        "effective_config": effective,
        "profile": getattr(settings, "PROFILE", "") or "",
        "param_count": sum(len(v) for v in effective.values()),
    }


def short_line(fingerprint: dict) -> str:
    """一行话，给 cli info / 阶段轨迹用。"""
    if not fingerprint:
        return "无配置指纹"
    profile = fingerprint.get("profile") or "默认"
    comps = fingerprint.get("components") or {}
    detail = " / ".join(f"{k}={v}" for k, v in comps.items())
    return (
        f"{CONFIG_FINGERPRINT_SCHEMA} {fingerprint.get('hash', '')}"
        f"（profile={profile}；{fingerprint.get('param_count', 0)} 项；{detail}）"
    )


def diff_fingerprints(a: dict, b: dict) -> dict:
    """对比两份指纹：整体是否同一口径 + 逐参数差异。报告对比与门禁都用它。"""
    same = bool(a and b) and a.get("hash") == b.get("hash")
    changes: dict[str, dict[str, Any]] = {}
    ea = (a or {}).get("effective_config") or {}
    eb = (b or {}).get("effective_config") or {}
    for group in sorted(set(ea) | set(eb)):
        ga, gb = ea.get(group) or {}, eb.get(group) or {}
        for name in sorted(set(ga) | set(gb)):
            before, after = ga.get(name), gb.get(name)
            if before != after:
                changes[f"{group}.{name}"] = {"before": before, "after": after}
    return {
        "same": same,
        "hash_a": (a or {}).get("hash", ""),
        "hash_b": (b or {}).get("hash", ""),
        "changes": changes,
    }


__all__ = [
    "CONFIG_FINGERPRINT_SCHEMA",
    "CONFIG_GROUPS",
    "SENSITIVE_STEMS",
    "NOT_FINGERPRINTED",
    "fingerprinted_names",
    "build_config_fingerprint",
    "short_line",
    "diff_fingerprints",
]
