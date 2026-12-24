"""PaperSpine 四项能力本地化测试：审阅文献 / 进行分析 / 绘制科学数据 / 聊天交付可编辑论文。

全部纯离线，不碰 data/ 与 Qdrant；期望值手工独立核算，不直接引用被测常量。
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.pipelines.manuscript_delivery import assemble_manuscript, parse_chat_intake
from app.pipelines.research_analysis import (
    analyze_table,
    render_literature_review_md,
    review_literature,
    validate_evidence_ledger,
    validate_results_table,
)
from app.pipelines.scientific_figures import (
    build_figure_story,
    render_figure_caption,
    render_scientific_svg,
    validate_figure_story,
)

CSV = "group,score,sd\nBaseline,78.1,2.4\nImproved,85.2,1.9\nAblation,81.0,2.1\n"
EVIDENCE = [
    "[E1] Attention Is All You Need doi:10.48550/arXiv.1706.03762 reports 28.4 BLEU on WMT 2014.",
    "[E2] Sequence to Sequence Learning doi:10.48550/arXiv.1409.3215 achieves 85.2% mAP on dataset X.",
    "[E3] Deep Residual Learning doi:10.48550/arXiv.1512.03385 achieves 78.1% mAP on dataset X.",
]
RESULTS_MD = """# Results
| Results Unit | Contribution Claim Tested | Result/Evidence | Figure/Table | Confirmatory Condition | Allowed Interpretation | Interpretation NOT Allowed |
| --- | --- | --- | --- | --- | --- | --- |
| 4.1 Main | C1: 改进方法优于基线 | 85.2 vs 78.1 mAP | fig:main | 数据集 X 匹配预算 | 仅该条件下更优 | 不得推广到其它域 |
"""


def _ledger():
    return {
        "schema_version": "1.0",
        "status": "manuscript_ready",
        "records": {
            "sources": [{"id": "S001", "kind": "user_material", "evidence_locator": "data.csv#row-2",
                         "sha256": "abc", "verification_state": "user_authoritative"}],
            "claims": [{"id": "C001", "text": "改进方法在 X 上更高", "boundary": "仅限 X",
                        "source_ids": ["S001"], "result_ids": ["R001"], "used_in_final": True}],
            "numeric_facts": [{"id": "N001", "value": "85.2", "unit": "mAP",
                               "source_ids": ["S001"], "result_ids": ["R001"],
                               "verification_state": "user_authoritative", "evidence_locator": "data.csv#row-2"}],
            "methods": [{"id": "M001", "name": "描述统计", "source_ids": ["S001"], "result_ids": ["R001"],
                         "verification_state": "user_authoritative", "evidence_locator": "analysis.json"}],
            "outcomes": [{"id": "O001", "name": "mAP", "definition": "平均精度均值", "source_ids": ["S001"]}],
            "results": [{"id": "R001", "claim_ids": ["C001"], "numeric_fact_ids": ["N001"],
                         "method_ids": ["M001"], "outcome_ids": ["O001"], "source_ids": ["S001"],
                         "conditions": "数据集 X", "uncertainty": "样本量小",
                         "verification_state": "user_authoritative", "evidence_locator": "data.csv#row-2"}],
        },
    }


def _figure_bundle(manuscript_text: str = ""):
    analysis = analyze_table(CSV, group_by="group", value_column="score")
    figure = render_scientific_svg(analysis, x_field="group", y_field="score", err_field="sd", kind="bar")
    story = build_figure_story(
        analysis, figure_id="fig1", label="fig:main",
        scientific_question="改进组是否更高", claim="改进组均值高于基线",
        intended_conclusion="描述性差异", claim_boundary="仅限数据集 X",
        results_units=["4.1"], hero_panel="A", source_data=figure["data_sha256"],
    )
    return analysis, figure, story


class TestLiteratureReview:
    def test_evidence_ids_and_unique_source_identities(self):
        review = review_literature("数据集 X 上的 mAP 如何？", EVIDENCE)
        assert review["evidence_ids"] == ["E1", "E2", "E3"]
        assert review["sources"]["unique_identities"] == 3
        assert review["stats"]["finding_count"] >= 3
        assert all(f["snippet"] and f["boundary"] for f in review["findings"])

    def test_doi_identity_dedups_relabelled_source(self):
        a = "[E1] Attention Is All You Need doi:10.48550/arXiv.1706.03762 reports 28.4 BLEU."
        b = "[E2] Same paper with another tag doi:10.48550/arXiv.1706.03762 reports 28.4 BLEU."
        review = review_literature("BLEU 结果", [a, b])
        assert review["sources"]["unique_identities"] == 1
        assert review["sources"]["duplicated_source_uses"] == len(review["findings"]) - 1

    def test_conflict_between_sources_is_surfaced(self):
        review = review_literature("mAP 对比", EVIDENCE[1:])
        assert review["conflicts"]
        assert review["conflicts"][0]["kind"] == "metric"

    def test_multiline_evidence_file_splits_blocks(self):
        review = review_literature("mAP", ["\n".join(EVIDENCE)])
        assert review["evidence_ids"] == ["E1", "E2", "E3"]

    def test_empty_evidence_never_claims_hallucination(self):
        review = review_literature("任意问题", [])
        assert review["findings"] == []
        assert review["sources"]["unique_identities"] == 0
        assert "未检出" in render_literature_review_md(review)


class TestDataAnalysis:
    def test_descriptive_stats_are_independently_correct(self):
        out = analyze_table(CSV)
        stats = out["column_stats"]["score"]
        # 手工核算：(78.1 + 85.2 + 81.0) / 3 = 244.3 / 3 = 81.4333
        assert stats["n"] == 3
        assert stats["mean"] == pytest.approx(81.4333)
        assert stats["median"] == 81.0
        assert stats["min"] == 78.1
        assert stats["max"] == 85.2
        assert stats["stdev"] > 3.0

    def test_group_comparison_and_baseline(self):
        out = analyze_table(CSV, group_by="group", value_column="score")
        assert [g["label"] for g in out["groups"]] == ["Ablation", "Baseline", "Improved"]
        comp = {c["group"]: c for c in out["comparison"]}
        # 手工核算：Improved 85.2 - Baseline 78.1 = 7.1；7.1 / 78.1 * 100 = 9.0909%
        assert comp["Improved"]["delta_mean"] == pytest.approx(7.1)
        assert comp["Improved"]["relative_change_pct"] == pytest.approx(9.0909, abs=1e-3)
        assert comp["Improved"]["baseline"] == "Baseline"
        explicit = analyze_table(CSV, group_by="group", value_column="score", baseline="Ablation")
        assert explicit["baseline"] == "Ablation"
        assert {c["group"]: c["delta_mean"] for c in explicit["comparison"]}["Improved"] == pytest.approx(4.2)

    def test_missing_values_excluded_and_counted(self):
        out = analyze_table("score,sd\n1.0,0.2\nNA,0.3\n3.0,\n")
        assert out["column_stats"]["score"]["n"] == 2
        assert out["column_stats"]["score"]["missing"] == 1
        assert out["column_stats"]["score"]["mean"] == 2.0
        assert out["column_stats"]["sd"]["n"] == 2

    def test_json_and_tsv_inputs(self):
        j = json.dumps([{"g": "A", "v": 2}, {"g": "B", "v": 4}])
        assert analyze_table(j)["column_stats"]["v"]["mean"] == 3.0
        assert analyze_table("g\tv\nA\t2\nB\t4")["column_stats"]["v"]["median"] == 3.0

    def test_unit_from_header_and_explicit_override(self):
        assert analyze_table("score (ms)\n1\n3")["column_stats"]["score (ms)"]["unit"] == "ms"
        assert analyze_table("score\n1\n3", unit="dB")["column_stats"]["score"]["unit"] == "dB"

    def test_invalid_group_column_raises(self):
        with pytest.raises(ValueError, match="分组列或数值列不存在"):
            analyze_table(CSV, group_by="missing", value_column="score")


class TestResultsValidationAndLedger:
    def test_results_table_pass(self):
        out = validate_results_table(RESULTS_MD)
        assert out["ok"] and out["row_count"] == 1 and out["mapped_rows"] == 1

    def test_metric_only_row_is_error(self):
        md = "| Results Unit | Contribution Claim Tested | Result/Evidence |\n|---|---|---|\n| 4.1 |  | 85.2 mAP |"
        out = validate_results_table(md)
        assert not out["ok"]
        assert any("metric-only" in item for item in out["findings"])

    def test_missing_interpretation_columns_warn_only(self):
        md = "| Results Unit | Contribution Claim Tested | Result/Evidence | Allowed Interpretation | Interpretation NOT Allowed |\n|---|---|---|---|---|\n| 4.1 | C1 | 85.2 |  |  |"
        out = validate_results_table(md)
        assert out["ok"]
        assert len(out["warnings"]) == 2

    def test_ledger_planning_and_final(self):
        assert validate_evidence_ledger(_ledger(), phase="final")["ok"]
        planning = json.loads(json.dumps(_ledger()))
        planning["status"] = "analysis_ready"
        planning["records"]["claims"][0]["used_in_final"] = False
        assert validate_evidence_ledger(planning, phase="planning")["ok"]
        assert not validate_evidence_ledger(planning, phase="final")["ok"]

    def test_ledger_rejects_bad_id_and_cross_prefix(self):
        ledger = _ledger()
        ledger["records"]["claims"][0]["id"] = "X001"
        ledger["records"]["claims"][0]["source_ids"] = ["R001"]
        out = validate_evidence_ledger(ledger, phase="final")
        assert not out["ok"]
        assert any("不合法" in item for item in out["findings"])
        assert any("应为 S###" in item for item in out["findings"])

    def test_ledger_requires_boundary_conditions_uncertainty(self):
        ledger = _ledger()
        ledger["records"]["claims"][0]["boundary"] = ""
        ledger["records"]["results"][0]["conditions"] = ""
        ledger["records"]["results"][0]["uncertainty"] = ""
        out = validate_evidence_ledger(ledger, phase="final")
        assert sum(1 for item in out["findings"] if "boundary" in item or "conditions" in item or "uncertainty" in item) == 3


class TestScientificFigures:
    def test_svg_is_well_formed_and_contains_units_and_provenance(self):
        _, figure, story = _figure_bundle()
        root = ElementTree.fromstring(figure["svg"])
        assert root.tag.endswith("svg")
        assert root.find("{http://www.w3.org/2000/svg}desc") is not None
        assert "n=3" in figure["svg"]
        assert figure["data_sha256"][:12] in figure["svg"]
        assert validate_figure_story(story, asset_sha256=figure["sha256"],
                                     declared_asset_sha256=figure["sha256"])["ok"]

    def test_all_kinds_render(self):
        a = analyze_table(CSV)
        for kind in ("bar", "line", "scatter"):
            out = render_scientific_svg(a, x_field="group", y_field="score", kind=kind)
            assert ElementTree.fromstring(out["svg"]) is not None

    def test_story_requires_hero_panel_and_body_reference(self):
        _, figure, story = _figure_bundle()
        story["hero_panel"] = "Z"
        out = validate_figure_story(story, manuscript_text="# 正文\n没有任何图标签")
        assert not out["ok"]
        assert any("hero_panel" in item for item in out["findings"])
        assert any("正文未引用" in item for item in out["findings"])

    def test_caption_contains_panel_unit_and_boundary(self):
        a, figure, story = _figure_bundle()
        caption = render_figure_caption(story, figure, a)
        assert "面板 A" in caption and "n=3" in caption and "仅限数据集 X" in caption
        assert "误差棒为 `sd`" in caption


class TestChatIntakeAndDelivery:
    def test_chat_intake_natural_language_and_missing_questions(self):
        state = parse_chat_intake("标题：《离线科研工作流》, 场景：report, 语言：中文")
        assert state["complete"]
        assert state["intake"]["title"] == "离线科研工作流"
        assert state["intake"]["scene"] == "report"
        partial = parse_chat_intake("我要投稿")
        assert partial["missing_fields"] == ["title"]
        assert partial["questions"]

    def test_chat_intake_merges_turns_and_json(self):
        first = parse_chat_intake('{"title": "A Study"}')
        second = parse_chat_intake("场景：conference，语言：英文", current=first["intake"])
        assert second["complete"]
        assert second["intake"]["title"] == "A Study"
        assert second["intake"]["scene"] == "conference"
        assert second["intake"]["output_language"] == "en"

    def test_deliver_packages_editable_sources_and_receipt(self, tmp_path):
        intake = parse_chat_intake("标题：《离线科研工作流》, 场景：report, 语言：中文")["intake"]
        a, figure, story = _figure_bundle()
        caption = render_figure_caption(story, figure, a)
        sections = [{"heading": "结果", "body": "见 [E2] 与 fig:main，85.2% mAP 高于 78.1% mAP。"}]
        res = assemble_manuscript(
            intake, sections=sections, evidence_blocks=EVIDENCE,
            evidence_ledger=_ledger(), figure_story=story,
            figure_svg=figure["svg"], figure_caption=caption,
            output_dir=tmp_path / "out",
        )
        assert res["ok"], res.get("findings")
        names = {f["path"] for f in res["files"]}
        assert {"manuscript.md", "manuscript.docx", "figures/fig1.svg", "captions.md",
                "figure_story.json", "evidence_ledger.json", "receipt.json", "README.md"} <= names
        with zipfile.ZipFile(res["zip_path"]) as z:
            assert "manuscript.docx" in z.namelist()
            assert z.read("manuscript.md").decode("utf-8").startswith("# 离线科研工作流")
        receipt = json.loads((tmp_path / "out" / "receipt.json").read_text(encoding="utf-8"))
        assert receipt["scientific_readiness_inferred"] is False
        assert len(receipt["files"]) == len(names) - 1

    def test_deliver_blocks_dangling_evidence_and_bad_story(self, tmp_path):
        intake = parse_chat_intake("标题：《X》, 场景：report, 语言：中文")["intake"]
        _, figure, story = _figure_bundle()
        story["hero_panel"] = "NOPE"
        res = assemble_manuscript(
            intake,
            sections=[{"heading": "结果", "body": "引用 [E9] 但证据里没有。"}],
            evidence_blocks=EVIDENCE,
            figure_story=story, figure_svg=figure["svg"],
            output_dir=tmp_path / "blocked",
        )
        assert not res["ok"] and res["stage"] == "guard"
        assert any("NOPE" in item or "hero_panel" in item for item in res["findings"])
        assert not (tmp_path / "blocked" / "literag_manuscript.zip").exists()

    def test_deliver_requires_complete_intake(self, tmp_path):
        res = assemble_manuscript({}, sections=[{"heading": "A", "body": "正文"}], output_dir=tmp_path)
        assert not res["ok"] and res["stage"] == "intake"
        assert "title" in res["missing_fields"]


class TestWorkflowAPI:
    @pytest.fixture
    def client(self):
        with TestClient(create_app()) as c:
            yield c

    def test_presets_and_intake(self, client):
        presets = client.get("/api/v1/workflow/presets").json()
        assert len(presets) == 4
        assert {p["id"] for p in presets} == {
            "literature-review", "data-analysis", "scientific-figure", "manuscript-delivery"
        }
        state = client.post("/api/v1/workflow/intake", json={"message": "标题：《API 稿件》"}).json()
        assert state["complete"] and state["intake"]["title"] == "API 稿件"

    def test_deliver_json_and_zip(self, client):
        intake = {"title": "API 稿件", "scene": "report", "output_language": "zh"}
        payload = {"intake": intake, "sections": [{"heading": "结果", "body": "见 [E1]。"}],
                   "evidence_blocks": ["[E1] real evidence text."]}
        res = client.post("/api/v1/workflow/deliver", json=payload)
        assert res.status_code == 200, res.text
        assert res.json()["ok"]
        z = client.post("/api/v1/workflow/deliver/zip", json=payload)
        assert z.status_code == 200
        assert z.headers["content-type"] == "application/zip"
        assert zipfile.ZipFile(__import__("io").BytesIO(z.content)).testzip() is None

    def test_deliver_incomplete_intake_returns_422(self, client):
        res = client.post("/api/v1/workflow/deliver", json={
            "intake": {}, "sections": [{"heading": "A", "body": "B"}]
        })
        assert res.status_code == 422
        assert "title" in res.json()["error"]["details"]["missing_fields"]
