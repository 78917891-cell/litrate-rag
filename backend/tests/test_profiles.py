"""命名配置预设测试（借鉴 paper-qa 的 -s high_quality/fast/debug）。

最要紧的两条：
1. `high_quality` 必须**等于今天的默认值**——它是「什么都不改」的参照系，
   不能变成偷偷调整所有人默认行为的后门；
2. 三个预设必须覆盖**同一组键**——否则 `.env` 的 PROFILE 与 CLI 的 `-s` 叠加时，
   上一个预设设过的值会残留在下一个预设里（串味），而这种 bug 极难在运行时发现。
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.profiles import (
    PROFILE_DEBUG,
    PROFILE_FAST,
    PROFILE_HIGH_QUALITY,
    PROFILE_KEYS,
    PROFILE_NAMES,
    apply_profile,
    describe_profile,
    get_profile,
    list_profiles,
    normalize,
    profile_report,
)


def test_normalize_accepts_hyphen_space_and_case():
    assert normalize("High Quality") == "high_quality"
    assert normalize(" HIGH-QUALITY ") == "high_quality"
    assert normalize("") == ""


def test_all_profiles_cover_the_same_keys():
    for profile in list_profiles():
        assert set(profile.overrides) == set(PROFILE_KEYS), profile.name


def test_all_override_keys_are_real_settings_fields():
    # 打错一个字母（例如 HYDE_ENABLE）会静默失效，这里直接挡死
    fields = set(Settings.model_fields)
    for profile in list_profiles():
        unknown = set(profile.overrides) - fields
        assert not unknown, f"{profile.name} 里的 {unknown} 不是 Settings 字段"


def test_high_quality_matches_todays_defaults():
    settings, report = apply_profile(Settings(), PROFILE_HIGH_QUALITY)
    assert report["changed"] == {}, "high_quality 不允许改动任何一个默认值"
    for key in PROFILE_KEYS:
        assert getattr(settings, key) == getattr(Settings(), key)
    assert settings.PROFILE == PROFILE_HIGH_QUALITY


def test_fast_turns_off_model_roundtrips_but_keeps_rule_based_checks():
    settings, report = apply_profile(Settings(), PROFILE_FAST)
    assert settings.AGENTIC_SUFFICIENCY_ENABLED is False
    assert settings.EVIDENCE_GRADING_ENABLED is False
    assert settings.REFLEXION_ENABLED is False
    assert settings.FAITHFULNESS_CHECK_ENABLED is False
    assert settings.HYDE_ENABLED is False
    assert settings.MAX_VLM_FIGURES_PER_ANSWER == 0
    # 纯规则、零模型成本的环节不该被「快速」关掉
    assert settings.CLAIM_CHECK_ENABLED is True
    assert settings.TYPED_ANSWER_ENABLED is True
    assert report["changed"]["RERANK_TOP_K"] == [6, 4]


def test_debug_keeps_everything_but_stops_trimming_and_caching():
    settings, _ = apply_profile(Settings(), PROFILE_DEBUG)
    assert settings.CACHE_ENABLED is False
    assert settings.ANSWER_MAX_SOURCES == 0  # 0 = 不裁来源
    assert settings.EVIDENCE_RELEVANCE_CUTOFF == 1.0
    assert settings.RERANK_TOP_K >= 6


def test_applying_two_profiles_in_a_row_does_not_leak_the_first():
    first, _ = apply_profile(Settings(), PROFILE_FAST)
    second, _ = apply_profile(first, PROFILE_HIGH_QUALITY)
    # fast 把 RERANK_TOP_K 改成 4；切到 high_quality 后必须回到 6，不能残留
    assert second.RERANK_TOP_K == 6
    assert second.AGENTIC_SUFFICIENCY_ENABLED is True
    assert second.PROFILE == PROFILE_HIGH_QUALITY


def test_unknown_profile_raises_with_available_names():
    with pytest.raises(ValueError) as exc:
        apply_profile(Settings(), "turbo")
    for name in PROFILE_NAMES:
        assert name in str(exc.value)


def test_empty_profile_changes_nothing():
    base = Settings()
    same, report = apply_profile(base, "")
    assert same is base
    assert report["name"] == ""


def test_settings_rejects_unknown_profile_from_env():
    with pytest.raises(ValidationError):
        Settings(PROFILE="turbo")
    assert Settings(PROFILE="FAST").PROFILE == PROFILE_FAST


def test_profile_report_flags_name_without_effective_params():
    # 只写名字不应用：响应不能替一个没生效的预设背书
    raw = Settings(PROFILE=PROFILE_FAST)
    report = profile_report(raw)
    assert report["name"] == PROFILE_FAST
    assert "mismatched" in report
    assert report["mismatched"]["ANSWER_MAX_SOURCES"] == {"expect": 4, "actual": 6}

    applied, _ = apply_profile(raw, PROFILE_FAST)
    assert "mismatched" not in profile_report(applied)


def test_profile_report_defaults_when_no_profile():
    report = profile_report(Settings())
    assert report["name"] == "" and report["label"] == "默认"


def test_get_settings_applies_profile_from_env(monkeypatch):
    monkeypatch.setenv("PROFILE", PROFILE_FAST)
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.PROFILE == PROFILE_FAST
        assert settings.ANSWER_MAX_SOURCES == 4
    finally:
        # lru_cache 会跨测试留下被污染的单例，必须清掉
        monkeypatch.delenv("PROFILE", raising=False)
        get_settings.cache_clear()


def test_describe_profile_mentions_the_switches_that_matter():
    line = describe_profile(get_profile(PROFILE_FAST))
    assert "fast" in line and "无 agentic" in line
    assert "topK=4" in line and "缓存开" in line
    assert "来源上限=不限" in describe_profile(get_profile(PROFILE_DEBUG))
