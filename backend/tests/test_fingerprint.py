"""检索配置指纹测试。

指纹的作用只有一个：让「两份报告能不能比」变成机器可判定的问题。因此测试重点不在 hash 值本身
（那是实现细节），而在四条口径：
1. 同参数必同 hash，且换一套参数只让对应那一组的分组件变；
2. **白名单不许漏登记**：名字命中检索语义词根的参数，要么进指纹、要么在排除表里写明理由；
3. 不影响质量口径的开关（缓存、跑在哪块硬件）不能改动 hash；
4. 预设名不进 hash——行为由参数决定，不由名字决定。
"""
import pytest

from app.core.config import Settings
from app.core.fingerprint import (
    CONFIG_FINGERPRINT_SCHEMA,
    CONFIG_GROUPS,
    NOT_FINGERPRINTED,
    SENSITIVE_STEMS,
    _normalize,
    build_config_fingerprint,
    diff_fingerprints,
    fingerprinted_names,
    short_line,
)


def _settings(**overrides) -> Settings:
    base = Settings()
    return base.model_copy(update=overrides) if overrides else base


def _fingerprint(**overrides) -> dict:
    return build_config_fingerprint(_settings(**overrides))


# --------------------------------------------------------------- 稳定性
def test_same_settings_same_hash():
    a, b = _fingerprint(), _fingerprint()
    assert a["hash"] == b["hash"]
    assert a["components"] == b["components"]


def test_hash_is_hex_and_schema_tagged():
    fp = _fingerprint()
    assert fp["schema"] == CONFIG_FINGERPRINT_SCHEMA
    assert len(fp["hash"]) == 16
    int(fp["hash"], 16)  # 不是十六进制会抛 ValueError


def test_param_count_matches_whitelist():
    """登记的项数与实际进指纹的项数必须一致，否则说明有参数被静默跳过。"""
    expected = sum(len(names) for names in CONFIG_GROUPS.values())
    fp = _fingerprint()
    assert fp["param_count"] == expected
    assert len(fingerprinted_names()) == expected
    assert set(fp["effective_config"]) == set(CONFIG_GROUPS)


# --------------------------------------------------------------- 参数影响面
def test_retrieval_param_changes_only_retrieval_component():
    before, after = _fingerprint(), _fingerprint(RERANK_TOP_K=12)
    assert before["hash"] != after["hash"]
    assert before["components"]["retrieval"] != after["components"]["retrieval"]
    for group in ("evidence", "generation", "models"):
        assert before["components"][group] == after["components"][group], group


def test_evidence_param_changes_only_evidence_component():
    before, after = _fingerprint(), _fingerprint(EVIDENCE_TOKEN_BUDGET=1200)
    assert before["components"]["evidence"] != after["components"]["evidence"]
    assert before["components"]["retrieval"] == after["components"]["retrieval"]


def test_model_identity_is_part_of_fingerprint():
    """换 embedding / reranker 会改排序，换 LLM 会改生成指标——两种都「不可比」。"""
    before = _fingerprint()
    assert _fingerprint(EMBED_MODEL="other-embed")["hash"] != before["hash"]
    assert _fingerprint(RERANK_MODEL="other-rerank")["hash"] != before["hash"]
    assert _fingerprint(LLM_MODEL="other-llm")["hash"] != before["hash"]


# --------------------------------------------------------------- 刻意排除项
def test_cache_switch_does_not_change_hash():
    """缓存只决定要不要重算，不改变质量口径：开关它不该被判成换了一套配置。"""
    assert _fingerprint()["hash"] == _fingerprint(CACHE_ENABLED=False)["hash"]


def test_rerank_device_does_not_change_hash():
    assert _fingerprint()["hash"] == _fingerprint(RERANK_DEVICE="cpu")["hash"]


def test_profile_name_does_not_change_hash():
    """预设名进 effective_config 之外的字段，不进 hash：同参数换名字不算换口径。"""
    a, b = _fingerprint(), _fingerprint(PROFILE="fast")
    assert a["hash"] == b["hash"]
    assert b["profile"] == "fast"  # 名字仍可查


# --------------------------------------------------------------- 归一
def test_float_noise_is_normalized():
    """0.72 与 0.7200000000000001 必须算出同一个 hash。"""
    a = _fingerprint(MAXSIM_BLEND_WEIGHT=0.72)
    b = _fingerprint(MAXSIM_BLEND_WEIGHT=0.72 + 1e-15)
    assert a["hash"] == b["hash"]


def test_normalize_keeps_bool_distinct_from_int():
    """bool 必须先于 int 判断，否则 True 会被折成 1，两种不同配置算出同一个指纹。"""
    assert _normalize(True) is True
    assert _normalize(1) == 1
    assert isinstance(_normalize(1), int) and not isinstance(_normalize(1), bool)


def test_normalize_rounds_float_to_six_digits():
    assert _normalize(0.1234567) == 0.123457
    assert _normalize([0.1 + 0.2]) == [0.3]


# --------------------------------------------------------------- 白名单完整性
def test_every_sensitive_setting_is_either_fingerprinted_or_excluded():
    """核心护栏：漏登记会让指纹「看着稳定」，实际漏掉了会改结果的参数。

    判定规则：名字命中检索语义词根的字段，必须在指纹白名单里，或在 NOT_FINGERPRINTED 里
    写明不纳入的理由。漏了这条测试就红——新增配置项时不会悄悄漏掉。
    """
    whitelist = set(fingerprinted_names())
    missing: list[str] = []
    for name in Settings.model_fields:
        upper = name.upper()
        if not any(stem in upper for stem in SENSITIVE_STEMS):
            continue
        if name in whitelist or name in NOT_FINGERPRINTED:
            continue
        missing.append(name)
    assert missing == [], f"这些参数命中检索词根却未登记：{missing}"


def test_excluded_entries_carry_a_reason():
    for name, reason in NOT_FINGERPRINTED.items():
        assert reason and len(reason) >= 8, name
        assert name not in fingerprinted_names()


# --------------------------------------------------------------- 对比与展示
def test_diff_reports_changed_parameter_names():
    a, b = _fingerprint(), _fingerprint(RERANK_TOP_K=12, EVIDENCE_TOKEN_BUDGET=1200)
    diff = diff_fingerprints(a, b)
    assert diff["same"] is False
    assert set(diff["changes"]) == {"retrieval.RERANK_TOP_K", "evidence.EVIDENCE_TOKEN_BUDGET"}
    assert diff["changes"]["retrieval.RERANK_TOP_K"]["after"] == 12


def test_diff_of_identical_fingerprints_is_empty():
    diff = diff_fingerprints(_fingerprint(), _fingerprint())
    assert diff["same"] is True
    assert diff["changes"] == {}


def test_short_line_carries_schema_hash_and_groups():
    line = short_line(_fingerprint())
    assert CONFIG_FINGERPRINT_SCHEMA in line
    assert "profile=默认" in line
    for group in CONFIG_GROUPS:
        assert f"{group}=" in line


def test_short_line_handles_missing_fingerprint():
    assert short_line({}) == "无配置指纹"


@pytest.mark.parametrize("group", list(CONFIG_GROUPS))
def test_each_group_is_non_empty_and_unique(group):
    names = CONFIG_GROUPS[group]
    assert names, f"{group} 组为空"
    assert len(set(names)) == len(names)


def test_no_parameter_registered_twice():
    names = fingerprinted_names()
    duplicated = {name for name in names if names.count(name) > 1}
    assert duplicated == set(), f"同一参数被登记在多组：{duplicated}"
