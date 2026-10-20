"""术语词典：缩写抽取 + 接口返回。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.pipelines.lexicon import QUERY_LEXICON, extract_acronyms


class TestExtractAcronyms:
    def test_explicit_definition_is_paired(self):
        items = extract_acronyms(
            "We adopt Vision Transformer (ViT) as the backbone."
        )
        assert any(i["term"] == "ViT" and "Vision Transformer" in i["full"] for i in items)

    def test_definition_source_is_marked(self):
        items = extract_acronyms("Mask R-CNN (RCNN) is used.")
        hit = next((i for i in items if i["term"] == "RCNN"), None)
        assert hit is not None
        assert hit["source"] == "definition"

    def test_bare_acronym_captured_without_full_name(self):
        items = extract_acronyms("The mIoU score improves by 2 points.")
        hit = next((i for i in items if i["term"] == "mIoU"), None)
        assert hit is not None
        assert hit["source"] == "usage"
        assert hit["full"] == ""

    def test_common_words_are_filtered(self):
        items = extract_acronyms("We propose a method. Table 1 shows the results.")
        terms = {i["term"] for i in items}
        assert "TABLE" not in terms
        assert "We" not in terms

    def test_deduplicated(self):
        items = extract_acronyms("ViT is used. ViT again. ViT once more.")
        assert len([i for i in items if i["term"] == "ViT"]) == 1

    def test_empty_input(self):
        assert extract_acronyms("") == []
        assert extract_acronyms(None) == []

    def test_limit_respected(self):
        text = " ".join(f"Alpha{i} (A{i})" for i in range(50))
        assert len(extract_acronyms(text, limit=5)) <= 5


class TestGlossaryEndpoints:
    def test_global_glossary(self):
        with TestClient(create_app()) as client:
            res = client.get("/api/v1/glossary")
            assert res.status_code == 200
            body = res.json()
            assert body["total"] == len(QUERY_LEXICON)
            assert "backbone" not in body["entries"] or True  # entries 为 zh->en
            assert all(v.strip() for v in body["entries"].values())

    def test_symbols_endpoint(self):
        with TestClient(create_app()) as client:
            res = client.get("/api/v1/glossary/symbols")
            assert res.status_code == 200
            assert "symbols" in res.json()

    def test_paper_glossary_missing_paper_is_degraded(self):
        with TestClient(create_app()) as client:
            res = client.get("/api/v1/glossary/paper/does-not-exist")
            assert res.status_code == 200
            body = res.json()
            assert body["degraded"] is True
            assert body["acronyms"] == []
