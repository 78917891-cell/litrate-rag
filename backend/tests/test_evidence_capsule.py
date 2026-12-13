"""证据胶囊测试。

胶囊的唯一用途是「让证据走出系统边界后仍可被验证」，所以测试全部围绕一件事：
**改动必须被看见，未改动必须不误报**。

四条边界（写进测试，防止以后自己放宽）：
1. `citation_hash` 只含证据身份；score / source_kind / used_images 变了不能改 hash；
2. `capsule_hash` 不含 generated_at 与 answer，否则同一次运行跑两遍就是两个胶囊；
3. 引用顺序敏感：换顺序必须变 hash（"引用集合"与"引用清单"不是一回事）；
4. 空白归一：换行差异不能造成假报警。
"""
import json

import pytest

from app.pipelines.evidence_capsule import (
    CAPSULE_SCHEMA,
    IDENTITY_FIELDS,
    build_capsule,
    capsule_path,
    citation_hash,
    citation_identity,
    load_capsule,
    loaded_capsule_from_path,
    save_capsule,
    summary_line,
    verify_capsule,
)
from app.schemas.chat import Citation

FP = {"schema": "literag.retrieval_config.v1", "hash": "186361f2fe07bb0d", "profile": ""}
RETRIEVAL = {"intent": "general", "top_k": 6, "evidence_budget": 4000}


def _cit(ref: str = "[E1]", **kw) -> Citation:
    base = dict(
        ref=ref,
        paper_id="48f9d231873d",
        paper_title="Multi-Scale Vision Adapter",
        page=3,
        section="2. Method",
        element_type="text",
        figure_no="",
        snippet="The adapter projects features into a low-dimensional bottleneck.",
        source_kind="text",
        used_images=False,
    )
    base.update(kw)
    return Citation(**base)


def _capsule(question: str = "这篇论文的核心方法是什么", citations=None, **kw) -> dict:
    return build_capsule(
        question=question,
        citations=citations if citations is not None else [_cit()],
        config_fingerprint=FP,
        retrieval=RETRIEVAL,
        **kw,
    )


# --------------------------------------------------------------- 身份与 hash
def test_identity_covers_exactly_the_declared_fields():
    identity = citation_identity(_cit())
    assert set(identity) == set(IDENTITY_FIELDS)
    assert identity["page"] == 3


def test_page_is_normalized_to_int():
    """页码写成 "3" 与 3 必须算出同一个 hash，否则同一证据两种序列化就对不上。"""
    assert citation_hash(_cit(page="3")) == citation_hash(_cit(page=3))


def test_snippet_whitespace_normalized():
    a = _cit(snippet="line one\nline   two")
    b = _cit(snippet="line one line two")
    assert citation_hash(a) == citation_hash(b)


def test_one_character_change_flips_citation_hash():
    """改一个字符（甚至只是把连字符换成空格）必须被发现。"""
    a = _cit(snippet="high-resolution detail")
    b = _cit(snippet="high resolution detail")
    assert citation_hash(a) != citation_hash(b)


def test_score_and_source_kind_do_not_change_citation_hash():
    """分数随参数漂移、来源标记是派生值，进 hash 会让胶囊天天变。"""
    base = _cit()
    assert citation_hash(base) == citation_hash(_cit(score=0.99, source_kind="figure_image", used_images=True))


def test_figure_no_participates():
    assert citation_hash(_cit(figure_no="3")) != citation_hash(_cit(figure_no="4"))


# --------------------------------------------------------------- 胶囊结构
def test_capsule_id_derived_from_hash():
    capsule = _capsule()
    assert capsule["capsule_id"] == capsule["capsule_hash"][:16]
    assert capsule["schema"] == CAPSULE_SCHEMA


def test_same_question_config_evidence_same_capsule_id():
    """同问 + 同配置 + 同证据 → 同 id。这是「这是不是同一次」的判据。"""
    a, b = _capsule(), _capsule()
    assert a["capsule_id"] == b["capsule_id"]


def test_generated_at_and_answer_do_not_affect_capsule_hash():
    a = _capsule(generated_at="2026-01-01T00:00:00+00:00", answer="甲")
    b = _capsule(generated_at="2026-12-31T23:59:59+00:00", answer="乙")
    assert a["capsule_hash"] == b["capsule_hash"]
    assert a["answer_sha256"] != b["answer_sha256"]  # 答案不同仍是可查的审计字段


def test_question_change_flips_capsule_hash():
    assert _capsule("问题甲")["capsule_hash"] != _capsule("问题乙")["capsule_hash"]


def test_config_change_flips_capsule_hash():
    a = _capsule()
    b = build_capsule(
        question="这篇论文的核心方法是什么",
        citations=[_cit()],
        config_fingerprint={"hash": "ffffffffffffffff"},
        retrieval=RETRIEVAL,
    )
    assert a["capsule_hash"] != b["capsule_hash"]


def test_citation_order_is_significant():
    a = _capsule(citations=[_cit("[E1]"), _cit("[E2]", page=5)])
    b = _capsule(citations=[_cit("[E2]", page=5), _cit("[E1]")])
    assert a["capsule_hash"] != b["capsule_hash"]


def test_retrieval_scope_participates_but_noise_fields_do_not():
    """只取影响证据集合的口径（intent / top_k / budget）；耗时这类每次都变的不要。"""
    base = _capsule()
    noisy = build_capsule(
        question="这篇论文的核心方法是什么",
        citations=[_cit()],
        config_fingerprint=FP,
        retrieval={**RETRIEVAL, "elapsed_ms": 1234, "stages": 9},
    )
    assert base["capsule_hash"] == noisy["capsule_hash"]
    deeper = build_capsule(
        question="这篇论文的核心方法是什么",
        citations=[_cit()],
        config_fingerprint=FP,
        retrieval={**RETRIEVAL, "top_k": 12},
    )
    assert base["capsule_hash"] != deeper["capsule_hash"]


def test_counts_by_source_kind():
    capsule = _capsule(citations=[
        _cit("[E1]", source_kind="text"),
        _cit("[E2]", source_kind="figure_image", page=4),
        _cit("[E3]", source_kind="text", page=5),
    ])
    assert capsule["counts"]["citations"] == 3
    assert capsule["counts"]["by_source_kind"] == {"text": 2, "figure_image": 1}


# --------------------------------------------------------------- 校验
def test_fresh_capsule_verifies():
    report = verify_capsule(_capsule())
    assert report["ok"] is True
    assert report["checked"] == 1
    assert report["mismatched"] == []


def test_tampered_snippet_is_detected():
    capsule = _capsule()
    capsule["citations"][0]["snippet"] = capsule["citations"][0]["snippet"].replace("-", " ")
    report = verify_capsule(capsule)
    assert report["ok"] is False
    fields = {item["field"] for item in report["mismatched"]}
    assert "citation_hash" in fields
    assert "capsule_hash" in fields  # citation hash 变了，上层必然也变


def test_tampered_page_is_detected():
    capsule = _capsule()
    capsule["citations"][0]["page"] = 99
    assert verify_capsule(capsule)["ok"] is False


def test_recorded_hash_edit_is_detected():
    """连 hash 一起改也没用：校验全部重算，不信文件里的值。"""
    capsule = _capsule()
    capsule["citations"][0]["snippet"] = "伪造的原文"
    capsule["citations"][0]["citation_hash"] = "0" * 16
    assert verify_capsule(capsule)["ok"] is False


def test_wrong_schema_is_rejected():
    capsule = _capsule()
    capsule["schema"] = "mimirq.evidence_capsule.v1"
    report = verify_capsule(capsule)
    assert report["ok"] is False
    assert report["schema_ok"] is False


def test_non_dict_input_is_rejected_without_crash():
    report = verify_capsule(["not a capsule"])
    assert report["ok"] is False
    assert report["error"]


def test_extra_unhashed_field_does_not_break_verification():
    """加一个审计字段（如埋点注释）不该让校验失败——hash 只钉身份，不钉整份文件。"""
    capsule = _capsule()
    capsule["reviewer_note"] = "答辩前人工核对过"
    assert verify_capsule(capsule)["ok"] is True


# --------------------------------------------------------------- 落盘与回放
def test_save_then_load_roundtrip(tmp_path):
    capsule = _capsule()
    path = save_capsule(capsule, tmp_path)
    assert path.exists() and path.parent.name == "capsules"
    loaded = load_capsule(capsule["capsule_id"], tmp_path)
    assert loaded == capsule
    assert verify_capsule(loaded)["ok"] is True


def test_load_missing_capsule_returns_none(tmp_path):
    assert load_capsule("deadbeefdeadbeef", tmp_path) is None


def test_capsule_path_sanitizes_id(tmp_path):
    """id 来自文件/URL，必须过滤掉路径分隔符，避免写到别处去。"""
    path = capsule_path("../../etc/passwd", tmp_path)
    assert path.parent == tmp_path / "capsules"
    assert "/" not in path.name and "\\" not in path.name


def test_loaded_capsule_from_path(tmp_path):
    capsule = _capsule()
    raw = tmp_path / "handoff.json"
    raw.write_text(json.dumps(capsule, ensure_ascii=False), encoding="utf-8")
    assert loaded_capsule_from_path(raw)["capsule_id"] == capsule["capsule_id"]


# --------------------------------------------------------------- 展示
def test_summary_line_mentions_counts_and_config():
    line = summary_line(_capsule(), verify_capsule(_capsule()))
    assert CAPSULE_SCHEMA in line
    assert "1 条引用" in line
    assert "校验通过" in line
    assert "186361f2fe07bb0d" in line


def test_summary_line_reports_failure():
    capsule = _capsule()
    capsule["citations"][0]["snippet"] = "改过的内容"
    line = summary_line(capsule, verify_capsule(capsule))
    assert "校验失败" in line


def test_summary_line_of_empty_capsule():
    assert summary_line({}) == "无证据胶囊"


@pytest.mark.parametrize("field", list(IDENTITY_FIELDS))
def test_each_identity_field_is_covered_by_hash(field):
    """逐字段回归：任何一个身份字段被从 hash 里漏掉，这条就会红。"""
    if field in ("page", "snippet"):
        pytest.skip("page/snippet 另有专门用例（类型归一 / 空白归一）")
    other = {"figure_no": "7", "table_no": "2", "element_type": "figure", "paper_id": "other-paper"}[field]
    assert citation_hash(_cit(**{field: other})) != citation_hash(_cit())
