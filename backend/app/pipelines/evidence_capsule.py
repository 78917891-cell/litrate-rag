"""证据胶囊：把「一次回答的证据」固化成可回放、可审计、可校验的对象（借鉴 ragvia）。

ragvia 的 `mimirq.evidence_capsule.v1` 把一次 retrieval 结果固化为证据对象，带
citation 级 hash 与 capsule 级 hash，可落盘、可回放、可用于 CI 门禁的 provenance 检查。

**这个模块解决 Literag 的一个边界问题**：`citation_check` 的逐字校验只在**本进程内**成立——
它拿本次回答的 snippet 去比对本次证据原文。可证据一旦导出系统外（评审拿到的报告、答辩时
截的图、交给老师核对的 JSON），就没人能验证「这条引用有没有被改过」。

所以胶囊做两件事：
1. **citation 级 hash**：把每条证据的「身份」——论文、页码、元素类型、图/表编号、正文片段——
   压成一个 hash。改一个字符，hash 就变。
2. **capsule 级 hash**：把「问题 + 配置指纹 + 全部 citation hash（顺序敏感）」再压成一个 hash，
   并直接用它派生 `capsule_id`。于是**同一问题 + 同一配置 + 同一证据 → 同一个胶囊 id**，
   重复跑可以判断「这是不是同一次」，而不是靠随机 uuid 猜。

刻意的取舍：
- `citation_hash` **不含 score / source_kind / used_images**。分数随参数与 rerank 稳定性漂移，
  来源标记是派生值；把它们算进去，胶囊会天天变，反而不可能用来做「同一次」的判据。
- `capsule_hash` **不含 generated_at 与 answer**。时间戳每次都变；答案受 temperature 影响不稳定。
  两者都作为审计字段保存，但不进 hash——进 hash 只会让胶囊不可复现。
- snippet 先做空白归一（`" ".join(split())`）。否则同一段原文因换行符差异算出两个 hash，
  校验会假报警。

纯规则、零模型、无 IO（除显式 save/load），stub 环境完全可用。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from app.schemas.chat import Citation

CAPSULE_SCHEMA = "literag.evidence_capsule.v1"
CAPSULE_DIR_NAME = "capsules"

# 参与 citation_hash 的字段：只放「证据身份」，不放随参数漂移的打分与派生标记
IDENTITY_FIELDS: tuple[str, ...] = (
    "paper_id",
    "page",
    "element_type",
    "figure_no",
    "table_no",
    "snippet",
)


def _norm_text(text: str) -> str:
    """空白归一：换行/tab/多空格统一成单空格，避免同一段原文算出两个 hash。"""
    return " ".join((text or "").split())


def _digest(payload: dict, size: int = 16) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:size]


def citation_identity(citation: Citation) -> dict:
    """一条引用的可校验身份（也是 hash 的原文，便于人工核对）。"""
    identity = {name: getattr(citation, name, "") for name in IDENTITY_FIELDS}
    identity["snippet"] = _norm_text(identity.get("snippet", ""))
    identity["page"] = int(identity.get("page") or 0)
    return identity


def citation_hash(citation: Citation) -> str:
    return _digest(citation_identity(citation), 16)


def _capsule_hash(*, question: str, config_hash: str, citation_hashes: list[str], retrieval: dict) -> str:
    return _digest(
        {
            "schema": CAPSULE_SCHEMA,
            "question": _norm_text(question),
            "config_hash": config_hash,
            "citations": citation_hashes,
            # 只取影响「证据集合」的检索口径；耗时、阶段数这类每次都变的不要
            "retrieval": {
                "intent": retrieval.get("intent", ""),
                "top_k": retrieval.get("top_k", 0),
                "evidence_budget": retrieval.get("evidence_budget", 0),
            },
        },
        32,
    )


def build_capsule(
    *,
    question: str,
    citations: list[Citation],
    config_fingerprint: dict,
    retrieval: dict | None = None,
    answer: str = "",
    generated_at: str = "",
) -> dict:
    """构建胶囊。`config_fingerprint` 传 `build_config_fingerprint()` 的结果。"""
    retrieval = retrieval or {}
    config_hash = (config_fingerprint or {}).get("hash", "")
    entries = []
    for c in citations:
        identity = citation_identity(c)
        entries.append(
            {
                "ref": c.ref,
                "paper_id": c.paper_id,
                "paper_title": c.paper_title,
                "page": identity["page"],
                "section": c.section,
                "element_type": c.element_type,
                "figure_no": c.figure_no,
                "table_no": c.table_no,
                "snippet": identity["snippet"],
                "image_url": c.image_url,
                # 派生信息：便于阅读，但不参与 hash
                "source_kind": c.source_kind,
                "used_images": c.used_images,
                "citation_hash": citation_hash(c),
            }
        )
    hashes = [e["citation_hash"] for e in entries]
    capsule_hash = _capsule_hash(
        question=question, config_hash=config_hash, citation_hashes=hashes, retrieval=retrieval
    )
    by_kind: dict[str, int] = {}
    for e in entries:
        kind = e["source_kind"] or "unknown"
        by_kind[kind] = by_kind.get(kind, 0) + 1
    return {
        "schema": CAPSULE_SCHEMA,
        "capsule_id": capsule_hash[:16],
        "capsule_hash": capsule_hash,
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "question": _norm_text(question),
        "config_fingerprint": {
            "hash": config_hash,
            "schema": (config_fingerprint or {}).get("schema", ""),
            "profile": (config_fingerprint or {}).get("profile", ""),
        },
        "retrieval": dict(retrieval),
        "citations": entries,
        "counts": {"citations": len(entries), "by_source_kind": by_kind},
        # 审计字段：不进 hash（见模块头取舍）
        "answer_sha256": hashlib.sha256((answer or "").encode("utf-8")).hexdigest()[:32] if answer else "",
        "integrity": {
            "citation_hashes": len(hashes),
            "all_present": all(bool(h) for h in hashes),
        },
    }


def verify_capsule(capsule: dict) -> dict:
    """重算每个 citation_hash 与 capsule_hash，报出被改动的位置。

    这是「证据能不能走出系统边界」的关键：不信任文件里的 hash，全部重算。
    """
    problem = ""
    if not isinstance(capsule, dict):
        return {"ok": False, "checked": 0, "mismatched": [], "capsule_hash_ok": False, "error": "不是合法 JSON 对象"}
    if capsule.get("schema") != CAPSULE_SCHEMA:
        problem = f"schema 不是 {CAPSULE_SCHEMA}（实际 {capsule.get('schema')!r}）"

    mismatched: list[dict] = []
    entries = capsule.get("citations") or []
    hashes: list[str] = []
    for entry in entries:
        identity = {name: entry.get(name, "") for name in IDENTITY_FIELDS}
        identity["snippet"] = _norm_text(identity.get("snippet", ""))
        identity["page"] = int(identity.get("page") or 0)
        actual = _digest(identity, 16)
        hashes.append(actual)
        recorded = entry.get("citation_hash", "")
        if actual != recorded:
            mismatched.append(
                {"ref": entry.get("ref", ""), "field": "citation_hash", "recorded": recorded, "actual": actual}
            )

    expect_capsule = _capsule_hash(
        question=capsule.get("question", ""),
        config_hash=(capsule.get("config_fingerprint") or {}).get("hash", ""),
        citation_hashes=hashes,
        retrieval=capsule.get("retrieval") or {},
    )
    recorded_capsule = capsule.get("capsule_hash", "")
    capsule_hash_ok = expect_capsule == recorded_capsule
    if not capsule_hash_ok:
        mismatched.append(
            {
                "ref": "capsule",
                "field": "capsule_hash",
                "recorded": recorded_capsule,
                "actual": expect_capsule,
            }
        )
    ok = capsule_hash_ok and not any(m["field"] == "citation_hash" for m in mismatched) and not problem
    return {
        "ok": ok,
        "checked": len(entries),
        "mismatched": mismatched,
        "capsule_hash_ok": capsule_hash_ok,
        "expect_capsule_hash": expect_capsule,
        "schema_ok": not problem,
        "error": problem,
    }


def capsule_path(capsule_id: str, root: Path) -> Path:
    safe = "".join(ch for ch in (capsule_id or "") if ch.isalnum() or ch in "-_")[:40]
    return root / CAPSULE_DIR_NAME / f"{safe}.json"


def save_capsule(capsule: dict, root: Path) -> Path:
    path = capsule_path(capsule.get("capsule_id", ""), root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(capsule, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_capsule(capsule_id: str, root: Path) -> dict | None:
    path = capsule_path(capsule_id, root)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def loaded_capsule_from_path(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def summary_line(capsule: dict, report: dict | None = None) -> str:
    """一行话，给响应摘要 / CLI / 阶段轨迹用。"""
    if not capsule:
        return "无证据胶囊"
    counts = capsule.get("counts") or {}
    kinds = counts.get("by_source_kind") or {}
    kind_text = " / ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "无"
    line = (
        f"{CAPSULE_SCHEMA} {capsule.get('capsule_id', '')}"
        f"（{counts.get('citations', 0)} 条引用；{kind_text}；配置 {capsule.get('config_fingerprint', {}).get('hash', '')}）"
    )
    if report:
        if report.get("ok"):
            line += "；校验通过"
        else:
            line += f"；校验失败 {len(report.get('mismatched') or [])} 处"
    return line


__all__ = [
    "CAPSULE_SCHEMA",
    "CAPSULE_DIR_NAME",
    "IDENTITY_FIELDS",
    "citation_identity",
    "citation_hash",
    "build_capsule",
    "verify_capsule",
    "capsule_path",
    "save_capsule",
    "load_capsule",
    "loaded_capsule_from_path",
    "summary_line",
]
