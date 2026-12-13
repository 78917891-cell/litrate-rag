"""检索质量门禁的纯函数测试。

不跑真实检索：`evaluate()` 要建容器、读向量库，属于集成测试的范畴，放人工跑。
这里只钉住三件容易悄悄失效的事：
1. 阈值文件的键写错必须报错，而不是静默 PASS（最危险的失败方式）；
2. `max_` 前缀的指标方向是「越小越好」，不能被当成下界；
3. 配置指纹不同时必须标 `comparable=false`，否则跨口径比出来的 Δ 会骗人。
"""
import json

import pytest

from scripts.retrieval_gate import (
    ALL_KEYS,
    GATE_SCHEMA,
    _comparable,
    check_metrics,
    compare_baseline,
    compare_baseline as _compare,  # 别名：避免和局部变量同名时读错
    format_report,
    load_thresholds,
)


def _write(tmp_path, doc: dict):
    path = tmp_path / "thresholds.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


# --------------------------------------------------------------- 阈值读取
def test_thresholds_split_overrides_default(tmp_path):
    path = _write(tmp_path, {
        "schema": GATE_SCHEMA,
        "default": {"retrieval_recall": 0.5, "hit_at_k": 0.8},
        "splits": {"dev": {"retrieval_recall": 0.7}},
    })
    dev = load_thresholds(path, "dev")
    assert dev["retrieval_recall"] == 0.7  # 划分项覆盖默认项
    assert dev["hit_at_k"] == 0.8  # 未覆盖的沿用默认
    assert load_thresholds(path, "held_out")["retrieval_recall"] == 0.5


def test_thresholds_unknown_key_raises(tmp_path):
    """键名写错＝门禁照报 PASS 但一条没查，必须炸出来。"""
    path = _write(tmp_path, {"default": {"recall@k": 0.8}})
    with pytest.raises(ValueError, match="未知指标"):
        load_thresholds(path, "all")


def test_thresholds_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_thresholds(tmp_path / "nope.json", "all")


def test_repo_thresholds_file_covers_every_gated_metric():
    """仓库里那份阈值文件必须把每个可判定指标都写上，否则等于门禁有洞。"""
    from scripts.retrieval_gate import DEFAULT_THRESHOLDS

    doc = json.loads(DEFAULT_THRESHOLDS.read_text(encoding="utf-8"))
    assert doc["schema"] == GATE_SCHEMA
    assert set(doc["default"]) == set(ALL_KEYS)


# --------------------------------------------------------------- 判定方向
def test_lower_bound_pass_and_fail():
    rows = check_metrics(
        {"retrieval_recall": 0.85, "hit_at_k": 0.5},
        {"retrieval_recall": 0.8, "hit_at_k": 0.9},
    )
    by_key = {row["key"]: row for row in rows}
    assert by_key["retrieval_recall"]["ok"] is True
    assert by_key["hit_at_k"]["ok"] is False
    assert by_key["hit_at_k"]["kind"] == "min"


def test_upper_bound_metric_is_inverted():
    """max_abstain_rate 越小越好：实测 0.05 对阈值 0.10 应 PASS，0.30 应 FAIL。"""
    ok_rows = check_metrics({"abstain_rate": 0.05}, {"max_abstain_rate": 0.10})
    bad_rows = check_metrics({"abstain_rate": 0.30}, {"max_abstain_rate": 0.10})
    assert ok_rows[0]["kind"] == "max"
    assert ok_rows[0]["ok"] is True
    assert bad_rows[0]["ok"] is False


def test_check_metrics_skips_metrics_without_threshold():
    """没设阈值的指标只报数不判定——不能默认按 0 判成 FAIL。"""
    rows = check_metrics({"retrieval_recall": 0.9, "precision_at_k": 0.1}, {"retrieval_recall": 0.8})
    assert [row["key"] for row in rows] == ["retrieval_recall"]


def test_check_metrics_rows_follow_fixed_order():
    metrics = {key.removeprefix("max_"): 0.5 for key in ALL_KEYS}
    thresholds = {key: 0.4 for key in ALL_KEYS}
    assert [row["key"] for row in check_metrics(metrics, thresholds)] == list(ALL_KEYS)


# --------------------------------------------------------------- 基线对比
def test_baseline_detects_drop_beyond_tolerance():
    baseline = {"metrics": {"retrieval_recall": 0.90, "hit_at_k": 1.0}}
    cmp = compare_baseline({"retrieval_recall": 0.80, "hit_at_k": 1.0}, baseline, tolerance=0.02)
    assert cmp["ok"] is False
    assert [item["key"] for item in cmp["regressions"]] == ["retrieval_recall"]
    assert cmp["regressions"][0]["delta"] == pytest.approx(-0.10, abs=1e-6)


def test_baseline_ignores_noise_within_tolerance():
    """掉 0.01 在 0.02 容差内，属噪声，不该报回归。"""
    cmp = _compare({"retrieval_recall": 0.89}, {"metrics": {"retrieval_recall": 0.90}}, tolerance=0.02)
    assert cmp["ok"] is True
    assert cmp["regressions"] == []


def test_baseline_treats_abstain_rise_as_regression():
    cmp = _compare({"abstain_rate": 0.20}, {"metrics": {"abstain_rate": 0.05}}, tolerance=0.02)
    assert cmp["ok"] is False
    assert cmp["regressions"][0]["key"] == "abstain_rate"


def test_baseline_missing_metrics_are_skipped():
    """基线里没有的指标不参与判定（阈值仍然管着它）。"""
    cmp = _compare({"retrieval_recall": 0.2}, {"metrics": {}}, tolerance=0.02)
    assert cmp["ok"] is True


# --------------------------------------------------------------- 口径可比性
def test_same_fingerprint_is_comparable():
    fp = {"hash": "abc123def456", "components": {}}
    comparable, reason = _comparable(fp, dict(fp))
    assert comparable is True
    assert "abc123def456"[:12] in reason


def test_different_fingerprint_is_not_comparable_and_lists_changes():
    from app.core.fingerprint import diff_fingerprints

    a = {
        "hash": "aaaa1111bbbb",
        "components": {"retrieval": "r1"},
        "effective_config": {"retrieval": {"RERANK_TOP_K": 6}},
    }
    b = {
        "hash": "cccc2222dddd",
        "components": {"retrieval": "r2"},
        "effective_config": {"retrieval": {"RERANK_TOP_K": 12}},
    }
    comparable, reason = _comparable(a, b)
    assert comparable is False
    assert "aaaa1111bbbb" in reason and "cccc2222dddd" in reason
    # 差异名字要落到「组.参数」，否则看不出是哪一类参数变了
    assert sorted(diff_fingerprints(a, b)["changes"]) == ["retrieval.RERANK_TOP_K"]
    assert "retrieval.RERANK_TOP_K" in reason


def test_missing_fingerprint_is_not_comparable():
    comparable, reason = _comparable({}, {"hash": "x"})
    assert comparable is False
    assert "缺少配置指纹" in reason


# --------------------------------------------------------------- 打印
def test_report_lines_show_verdict_and_baseline_note():
    result = {
        "metrics": {"retrieval_recall": 0.9, "abstain_rate": 0.0},
        "info": {"low_confidence_rate": 0.0, "avg_evidence": 4.0},
        "by_category": {"general": {"n": 3, "retrieval_recall": 1.0, "hit_at_k": 1.0}},
        "questions": 3,
        "top_k": 6,
        "config_fingerprint": {"hash": "deadbeefcafe"},
    }
    checks = check_metrics(result["metrics"], {"retrieval_recall": 0.8})
    baseline = {"compare": {"regressions": [], "tolerance": 0.02, "ok": True},
                "comparable": True, "reason": "配置指纹一致（deadbeefcafe）"}
    text = "\n".join(format_report(result, checks, baseline, "dev"))
    assert "retrieval_recall" in text and "[PASS]" in text
    assert "基线对比（可比）" in text
    assert "general" in text
