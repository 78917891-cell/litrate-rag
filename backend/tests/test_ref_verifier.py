"""参考文献元数据核验单测（期望值手工核算，不引用被测模块常量）。"""

from app.pipelines.ref_verifier import (
    REF_VERIFIER_VERSION,
    verify_crossref,
    verify_offline,
)


def test_version():
    assert REF_VERIFIER_VERSION == "ref-verifier-lex-v1"


def test_clean_entry_with_doi_is_check_suggested():
    # 离线只能确认格式，不能确认多源一致 → check_suggested
    r = verify_offline(
        key="smith2020", title="Attention Is All You Need",
        authors="Vaswani A and Shazeer N", year="2017",
        doi="10.48550/arxiv.1706.03762", pages="1-10",
    )
    assert r.confidence == "check_suggested"
    assert r.issues == ()


def test_bad_doi_format_is_needs_fix():
    r = verify_offline(key="x", title="T", doi="not-a-doi")
    assert r.confidence == "needs_fix"
    assert any(i.severity == "critical" and i.field == "doi" for i in r.issues)


def test_doi_year_conflict_is_warning():
    # DOI 含 2020，卷年写 2025 → 相差 5 年
    r = verify_offline(
        key="y", title="T", year="2025",
        doi="10.1016/j.2020.03.001",
    )
    assert r.confidence == "check_suggested"
    assert any(i.severity == "warning" and "卷年" in i.detail for i in r.issues)


def test_pages_reversed_is_critical():
    r = verify_offline(key="p", title="T", pages="125-120")
    assert r.confidence == "needs_fix"
    assert any(i.severity == "critical" and "倒置" in i.detail for i in r.issues)


def test_article_number_looks_like_digits():
    # SPIE 101880T 误写成 1018807 → 长纯数字告警
    r = verify_offline(key="s", title="T", pages="1018807")
    assert r.confidence == "check_suggested"
    assert any(i.severity == "warning" and "形近数字" in i.detail for i in r.issues)


def test_empty_entry_is_unverifiable():
    r = verify_offline(key="empty")
    assert r.confidence == "unverifiable"
    assert r.issues == ()


def test_crossref_404_degrades_without_crash():
    offline = verify_offline(key="z", title="T", doi="10.1109/4.482157")
    r = verify_crossref(offline, "10.1109/4.482157", None)
    assert r.confidence == "needs_fix"
    assert r.source == "offline+crossref"
    assert any("无法解析" in i.detail for i in r.issues)


def test_crossref_title_mismatch_is_critical():
    offline = verify_offline(key="m", title="Wrong Title", doi="10.1109/4.482157")
    cr = {
        "title": ["A Completely Different Paper"],
        "author": [{"given": "A", "family": "B"}],
        "volume": "4", "page": "482-487",
    }
    r = verify_crossref(offline, "10.1109/4.482157", cr)
    assert r.confidence == "needs_fix"
    assert any(i.severity == "critical" and i.field == "title" for i in r.issues)


def test_crossref_title_match_keeps_check_suggested():
    offline = verify_offline(key="ok", title="Attention Is All You Need",
                             doi="10.48550/arxiv.1706.03762")
    cr = {"title": ["Attention Is All You Need"], "author": [], "volume": "", "page": ""}
    r = verify_crossref(offline, "10.48550/arxiv.1706.03762", cr)
    assert r.confidence == "check_suggested"
    assert not any(i.field == "title" for i in r.issues)
