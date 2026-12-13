"""命名配置预设：`high_quality` / `fast` / `debug`（借鉴 paper-qa 的 `-s` 预设）。

paper-qa 用 `-s` 在「高质量 / 快速 / 调试」之间切换一整组参数，而不是让用户自己在十几个
旋钮里猜组合。Literag 的旋钮更多（自适应检索、L0 路由、HyDE、agentic 门禁、证据分级、
RCS、反思、忠实度、逐句核查、VLM 读图），更需要一套说得清的命名档位。

设计约定（改这份表之前先看完）：
1. **每个预设必须覆盖同一组键**。这样「先按 env 的 PROFILE 应用一次、再按 CLI 的
   --profile 覆盖一次」不会出现「fast 设的值残留在 debug 里」的串味问题。
2. `high_quality` 的值**等于今天的默认值**。它是「什么都不改」的参照系，
   不是「调得更猛」的愿望清单——否则等于偷偷改了所有人的默认行为。
3. 预设只动参数，不动代码路径。关掉某项就在轨迹里如实写「已关闭」，
   不做「关了但假装跑了」的假象。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings

PROFILE_VERSION = "profile-v1"

PROFILE_HIGH_QUALITY = "high_quality"
PROFILE_FAST = "fast"
PROFILE_DEBUG = "debug"

# 每个预设都必须提供这组键，应用后才不会互相串味（见模块头第 1 条）
PROFILE_KEYS: tuple[str, ...] = (
    "AGENTIC_SUFFICIENCY_ENABLED",
    "EVIDENCE_GRADING_ENABLED",
    "REFLEXION_ENABLED",
    "FAITHFULNESS_CHECK_ENABLED",
    "CLAIM_CHECK_ENABLED",
    "TYPED_ANSWER_ENABLED",
    "HYDE_ENABLED",
    "MAX_VLM_FIGURES_PER_ANSWER",
    "RERANK_TOP_K",
    "EVIDENCE_TOKEN_BUDGET",
    "ANSWER_MAX_SOURCES",
    "EVIDENCE_RELEVANCE_CUTOFF",
    "CACHE_ENABLED",
)


@dataclass(frozen=True)
class Profile:
    name: str
    label: str
    summary: str
    overrides: dict[str, Any] = field(default_factory=dict)


_PROFILES: dict[str, Profile] = {
    PROFILE_HIGH_QUALITY: Profile(
        name=PROFILE_HIGH_QUALITY,
        label="高质量",
        summary="全链路开着：agentic 补召回、证据分级、HyDE、VLM 读图、反思、忠实度自检",
        overrides={
            "AGENTIC_SUFFICIENCY_ENABLED": True,
            "EVIDENCE_GRADING_ENABLED": True,
            "REFLEXION_ENABLED": True,
            "FAITHFULNESS_CHECK_ENABLED": True,
            "CLAIM_CHECK_ENABLED": True,
            "TYPED_ANSWER_ENABLED": True,
            "HYDE_ENABLED": True,
            "MAX_VLM_FIGURES_PER_ANSWER": 5,
            "RERANK_TOP_K": 6,
            "EVIDENCE_TOKEN_BUDGET": 3200,
            "ANSWER_MAX_SOURCES": 6,
            "EVIDENCE_RELEVANCE_CUTOFF": 1.0,
            "CACHE_ENABLED": True,
        },
    ),
    PROFILE_FAST: Profile(
        name=PROFILE_FAST,
        label="快速",
        summary="砍掉所有需要模型往返的自检与读图，只留纯规则的压缩、逐句核查与结构化抽取",
        overrides={
            "AGENTIC_SUFFICIENCY_ENABLED": False,
            "EVIDENCE_GRADING_ENABLED": False,
            "REFLEXION_ENABLED": False,
            "FAITHFULNESS_CHECK_ENABLED": False,
            # 纯规则、零模型成本，关掉反而丢掉可信度卖点
            "CLAIM_CHECK_ENABLED": True,
            "TYPED_ANSWER_ENABLED": True,
            "HYDE_ENABLED": False,
            "MAX_VLM_FIGURES_PER_ANSWER": 0,
            "RERANK_TOP_K": 4,
            "EVIDENCE_TOKEN_BUDGET": 1600,
            "ANSWER_MAX_SOURCES": 4,
            "EVIDENCE_RELEVANCE_CUTOFF": 1.0,
            "CACHE_ENABLED": True,
        },
    ),
    PROFILE_DEBUG: Profile(
        name=PROFILE_DEBUG,
        label="调试",
        summary="全链路开着、但不裁剪不缓存：证据全摊开、阈值不裁、缓存关闭，用来复现问题",
        overrides={
            "AGENTIC_SUFFICIENCY_ENABLED": True,
            "EVIDENCE_GRADING_ENABLED": True,
            "REFLEXION_ENABLED": True,
            "FAITHFULNESS_CHECK_ENABLED": True,
            "CLAIM_CHECK_ENABLED": True,
            "TYPED_ANSWER_ENABLED": True,
            "HYDE_ENABLED": True,
            "MAX_VLM_FIGURES_PER_ANSWER": 5,
            "RERANK_TOP_K": 8,
            "EVIDENCE_TOKEN_BUDGET": 6000,
            # 0 = 不裁来源、cutoff=1.0 = 不按阈值裁：调试时要看见「本来有哪些」
            "ANSWER_MAX_SOURCES": 0,
            "EVIDENCE_RELEVANCE_CUTOFF": 1.0,
            # 缓存会让第二次提问跳过整条链路，正好灭掉要观察的过程
            "CACHE_ENABLED": False,
        },
    ),
}

PROFILE_NAMES: tuple[str, ...] = tuple(_PROFILES)


def normalize(name: str) -> str:
    """预设名归一：大小写、连字符、空格都能认，`High Quality` → `high_quality`。"""
    return (name or "").strip().lower().replace("-", "_").replace(" ", "_")


def get_profile(name: str) -> Profile | None:
    return _PROFILES.get(normalize(name))


def list_profiles() -> list[Profile]:
    return list(_PROFILES.values())


def apply_profile(settings: Settings, name: str) -> tuple[Settings, dict]:
    """把预设盖到 settings 上，返回 (新 settings, 报告)。未知名字直接报错，不静默放过。"""
    key = normalize(name)
    if not key:
        return settings, {"version": PROFILE_VERSION, "name": "", "label": "默认", "applied": {}}
    profile = _PROFILES.get(key)
    if profile is None:
        raise ValueError(
            f"未知配置预设「{name}」，可选：{', '.join(PROFILE_NAMES)}（留空=不改任何参数）"
        )

    changed: dict[str, list[Any]] = {}
    for k, v in profile.overrides.items():
        before = getattr(settings, k, None)
        if before != v:
            changed[k] = [before, v]

    updated = settings.model_copy(update={**profile.overrides, "PROFILE": key})
    report = {
        "version": PROFILE_VERSION,
        "name": profile.name,
        "label": profile.label,
        "summary": profile.summary,
        "applied": dict(profile.overrides),
        "changed": changed,
    }
    return updated, report


def profile_report(settings: Settings) -> dict:
    """给响应/轨迹用：当前进程到底跑在哪档预设上。

    会顺手核对「名字」与「实际参数」是否一致：直接 `Settings(PROFILE="fast")` 而不走
    `apply_profile` 时，名字写着 fast、参数还是默认值——这种情况必须报出来，
    否则响应就在替一个没生效的预设背书。
    """
    name = getattr(settings, "PROFILE", "") or ""
    profile = _PROFILES.get(name)
    if profile is None:
        return {"version": PROFILE_VERSION, "name": "", "label": "默认", "applied": {}}
    report = {
        "version": PROFILE_VERSION,
        "name": profile.name,
        "label": profile.label,
        "summary": profile.summary,
        "applied": dict(profile.overrides),
    }
    mismatched = {
        k: {"expect": v, "actual": getattr(settings, k, None)}
        for k, v in profile.overrides.items()
        if getattr(settings, k, None) != v
    }
    if mismatched:
        report["mismatched"] = mismatched
    return report


def describe_profile(profile: Profile) -> str:
    """一行话：名字 + 人话说明 + 关键开关。"""
    o = profile.overrides
    flags = []
    for key, on, off in (
        ("AGENTIC_SUFFICIENCY_ENABLED", "agentic", "无 agentic"),
        ("REFLEXION_ENABLED", "反思", "无反思"),
        ("FAITHFULNESS_CHECK_ENABLED", "忠实度", "无忠实度"),
        ("HYDE_ENABLED", "HyDE", "无 HyDE"),
    ):
        flags.append(on if o.get(key) else off)
    flags.append(f"topK={o['RERANK_TOP_K']}")
    flags.append(f"预算={o['EVIDENCE_TOKEN_BUDGET']}")
    flags.append(
        f"来源上限={o['ANSWER_MAX_SOURCES'] or '不限'}"
    )
    flags.append("缓存开" if o.get("CACHE_ENABLED") else "缓存关")
    return f"{profile.name:12s} {profile.label}｜{' / '.join(flags)}"


__all__ = [
    "PROFILE_VERSION",
    "PROFILE_HIGH_QUALITY",
    "PROFILE_FAST",
    "PROFILE_DEBUG",
    "PROFILE_KEYS",
    "PROFILE_NAMES",
    "Profile",
    "normalize",
    "get_profile",
    "list_profiles",
    "apply_profile",
    "profile_report",
    "describe_profile",
]
