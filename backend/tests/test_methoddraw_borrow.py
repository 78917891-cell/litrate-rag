"""MethodDraw 借鉴测试：公式做图（机制示意）与创新点线索扫描。

全部纯离线；期望值手工独立核算，不直接调用被测实现推导断言。
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.pipelines.formula_figure import (
    FormulaError,
    build_example,
    export_formula_figure,
    parse_formula,
    render_formula_caption,
    render_formula_svg,
)
from app.pipelines.innovation_finder import (
    export_innovation_scan,
    render_innovation_markdown,
    scan_method_innovation,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class TestFormulaParsing:
    def test_implicit_multiplication_and_unicode_operators(self):
        parsed = parse_formula("f = r + a(d − r)")
        assert parsed["parse_ok"]
        assert parsed["rhs"] == "r + a*(d - r)"
        assert set(parsed["symbols"]) == {"r", "a", "d"}
        assert parsed["mechanism_hint"] == "residual_gate"

        parsed2 = parse_formula("y = λx + (1−λ)c")
        assert parsed2["rhs"] == "λ*x + (1-λ)*c"
        assert parsed2["mechanism_hint"] == "weighted_update"

    def test_scientific_notation_not_split_as_implicit_mul(self):
        parsed = parse_formula("f = 2x + 1e-3")
        assert parsed["rhs"] == "2*x + 1e-3"
        assert parsed["mechanism_hint"] is None

    @pytest.mark.parametrize("bad", ["a.b + 1", "__import__('os')", "x[0] + 1", "a if b else c"])
    def test_rejects_unsafe_expression_forms(self, bad):
        with pytest.raises(FormulaError):
            parse_formula(bad)

    def test_generic_formula_has_no_mechanism_hint(self):
        parsed = parse_formula("f = (a + b) * c - d / 2")
        assert parsed["mechanism_hint"] is None
        assert parsed["symbols"] == ["a", "b", "c", "d"]


class TestFormulaMechanisms:
    def test_residual_gate_scalar_manual_values(self):
        # r=0.25, d=0.85, a=0.40 -> diff=0.60, gated=0.24, result=0.49
        ex = build_example("f = r + a * (d - r)", values={"r": 0.25, "d": 0.85, "a": 0.40})
        assert ex["mechanism"] == "residual_gate"
        assert ex["result"] == pytest.approx(0.49)
        step_values = [s["value"] for s in ex["steps"]]
        assert step_values[1] == pytest.approx(0.60)   # d - r
        assert step_values[2] == pytest.approx(0.24)   # a * diff
        assert step_values[3] == pytest.approx(0.49)   # 回加

    def test_residual_gate_vector_result(self):
        # diff=[0.4,-0.3], gated=[0.2,-0.15], result=[0.4,0.65]
        ex = build_example("f = r + a * (d - r)",
                           values={"r": [0.2, 0.8], "d": [0.6, 0.5], "a": 0.5})
        assert ex["result"] == pytest.approx([0.4, 0.65])
        assert ex["details"]["is_vector"] is True

    def test_residual_gate_rejects_out_of_range_gate(self):
        with pytest.raises(FormulaError, match="门控"):
            build_example("f = r + a * (d - r)", values={"r": 0.2, "d": 0.8, "a": 1.2})

    def test_weighted_update_manual_values(self):
        # λ=0.25, x=0.8, c=0.4 -> 0.25*0.8=0.2, 0.75*0.4=0.3, y=0.5
        ex = build_example("y = λx + (1−λ)c", values={"λ": 0.25, "x": 0.8, "c": 0.4})
        assert ex["mechanism"] == "weighted_update"
        assert ex["result"] == pytest.approx(0.5)
        assert ex["details"]["part1"] == pytest.approx([0.2])
        assert ex["details"]["part2"] == pytest.approx([0.3])

    def test_weighted_update_rejects_weight_outside_unit_interval(self):
        with pytest.raises(FormulaError, match="权重"):
            build_example("y = w * x + (1 - w) * c", values={"w": 1.5, "x": 1, "c": 2})

    def test_triplet_margin_active_and_inactive(self):
        # active: cutoff=0.3+0.4=0.7, gap=0.9-0.7=0.2
        active = build_example("L = max(0, d_pos + margin - d_neg)",
                               values={"d_pos": 0.3, "d_neg": 0.9, "margin": 0.4})
        assert active["mechanism"] == "triplet_margin"
        assert active["result"] == pytest.approx(0.2)
        assert active["details"]["active"] is True
        # inactive: cutoff=0.7, d_neg=0.6 -> gap<0 -> 0
        inactive = build_example("L = max(0, d_pos + margin - d_neg)",
                                 values={"d_pos": 0.3, "d_neg": 0.6, "margin": 0.4})
        assert inactive["result"] == 0.0
        assert inactive["details"]["active"] is False

    def test_masked_attention_manual_softmax(self):
        # row=1 -> only scores [0, 1]; softmax = [1/(1+e), e/(1+e), 0]
        ex = build_example(
            "softmax(Q * K**T / sqrt(d)) * V",
            mechanism="masked_attention",
            spec={"scores": [0.0, 1.0, 2.0], "row": 1,
                  "values": [[1, 0], [0, 1], [1, 1]]},
        )
        assert ex["mechanism"] == "masked_attention"
        w0, w1 = 1 / (1 + math.e), math.e / (1 + math.e)
        assert ex["details"]["weights"] == pytest.approx([w0, w1, 0.0])
        assert ex["details"]["weights"][2] == 0.0
        assert sum(ex["details"]["weights"]) == pytest.approx(1.0)
        assert ex["result"] == pytest.approx([w0, w1])

    def test_masked_attention_rejects_row_out_of_range(self):
        with pytest.raises(FormulaError, match="row"):
            build_example(mechanism="masked_attention",
                          spec={"scores": [1, 2, 3], "row": 5, "values": [[1], [2], [3]]})

    def test_topk_routing_renormalizes_only_selected(self):
        # top-2 of [0.15, 0.45, 0.05, 0.35] -> E2, E4; total 0.80 -> 0.5625 / 0.4375
        ex = build_example(mechanism="topk_routing",
                           spec={"scores": [0.15, 0.45, 0.05, 0.35], "k": 2})
        assert ex["result"] == pytest.approx({"2": 0.5625, "4": 0.4375})
        assert sum(ex["result"].values()) == pytest.approx(1.0)

    def test_topk_routing_tie_breaks_by_first_index(self):
        ex = build_example(mechanism="topk_routing", spec={"scores": [0.5, 0.5], "k": 1})
        assert ex["result"] == pytest.approx({"1": 1.0})

    def test_topk_routing_rejects_unnormalized_scores(self):
        with pytest.raises(FormulaError, match="之和必须为 1"):
            build_example(mechanism="topk_routing", spec={"scores": [0.3, 0.3], "k": 1})

    def test_distance_selection_and_tie_break(self):
        ex = build_example(mechanism="distance_selection",
                           spec={"points": [[0, 0], [3, 4], [1, 0]], "query": [0, 0]})
        assert ex["details"]["distances"] == pytest.approx([0.0, 5.0, 1.0])
        assert ex["result"] == 1
        tie = build_example(mechanism="distance_selection",
                            spec={"points": [[0, 0], [1, 0]], "query": [0.5, 0]})
        assert tie["result"] == 1  # C1，索引 0 优先

    def test_local_filter_cross_correlation(self):
        # 窗口 [[1,2],[3,4]] 与均匀核相加乘 = (1+2+3+4)/4 = 2.5
        ex = build_example(
            mechanism="local_filter",
            spec={"data": [[1, 2, 0, 0], [3, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
                  "kernel": [[0.25, 0.25], [0.25, 0.25]], "index": [0, 0]},
        )
        assert ex["result"] == pytest.approx(2.5)
        assert ex["details"]["output"][0][1] == pytest.approx(1.5)

    def test_local_filter_rejects_unnormalized_kernel(self):
        with pytest.raises(FormulaError, match="归一化核"):
            build_example(mechanism="local_filter",
                          spec={"data": [[1] * 4] * 4, "kernel": [[0.5, 0.5], [0.5, 0.5]], "index": [0, 0]})

    def test_generic_expression_evaluation_and_errors(self):
        # (1 + 2) * 3 - 4 / 2 = 9 - 2 = 7
        ex = build_example("f = (a + b) * c - d / 2", values={"a": 1, "b": 2, "c": 3, "d": 4})
        assert ex["mechanism"] == "generic_expression"
        assert ex["result"] == pytest.approx(7.0)
        assert [s["value"] for s in ex["steps"]] == pytest.approx([3.0, 9.0, 2.0, 7.0])
        with pytest.raises(FormulaError, match="缺少符号"):
            build_example("f = (a + b) * c", values={"a": 1})
        with pytest.raises(FormulaError, match="除以 0"):
            build_example("f = a / b", values={"a": 1, "b": 0})
        with pytest.raises(FormulaError):
            build_example("f = x ** 0.5", values={"x": -1})


class TestFormulaFigureOutput:
    def test_svg_is_wellformed_editable_and_contains_computed_values(self):
        fig = export_formula_figure("f = r + a * (d - r)",
                                    values={"r": 0.25, "d": 0.85, "a": 0.40},
                                    title="残差门控测试")
        root = ElementTree.fromstring(fig["svg"])
        assert root.attrib["data-mechanism"] == "residual_gate"
        assert root.attrib["data-version"] == "formula-figure-lex-v1"
        ids = [el.attrib["id"] for el in root.iter() if "id" in el.attrib]
        assert len(ids) >= 20 and len(ids) == len(set(ids))
        assert "0.49" in fig["svg"]
        assert "<script" not in fig["svg"] and "<image" not in fig["svg"]
        desc = next((el.text or "" for el in root.iter() if el.tag.endswith("desc")), "")
        assert "schematic=true" in desc and "示意" in desc
        assert fig["schematic"] is True
        assert len(fig["sha256"]) == 64

    def test_caption_declares_schematic_and_boundary(self):
        ex = build_example("y = w * x + (1 - w) * c", values={"w": 0.25, "x": 0.8, "c": 0.4})
        fig = render_formula_svg(ex)
        caption = render_formula_caption(ex, fig)
        assert "机制示意" in caption
        assert "不代表论文实测结果" in caption
        assert "y = w * x + (1 - w) * c" in caption
        assert fig["sha256"][:12] in caption

    def test_attention_and_local_filter_svg_render(self):
        att = export_formula_figure(
            mechanism="masked_attention",
            spec={"scores": [0.6, 1.7, -0.3], "row": 1,
                  "values": [[0.2, 0.8], [0.9, 0.1], [0.4, 0.7]]},
        )
        assert ElementTree.fromstring(att["svg"]).attrib["data-mechanism"] == "masked_attention"
        loc = export_formula_figure(
            mechanism="local_filter",
            spec={"data": [[0.1, 0.2, 0.3, 0.4]] * 4,
                  "kernel": [[0.25, 0.25], [0.25, 0.25]], "index": [1, 1]},
        )
        assert ElementTree.fromstring(loc["svg"]).attrib["data-mechanism"] == "local_filter"
        assert loc["example"]["result"] == pytest.approx(0.25)


class TestInnovationScan:
    TEXT = (
        "# 方法\n"
        "传统单遍重建只使用窗口本身。\n"
        "与常规单遍重建不同，本文提出把第一遍重建偏差作为反馈矩阵送入第二遍注意力 [E1]。\n"
        "该反馈机制显著提升 F1。\n"
        "训练使用 AdamW 优化器，批量大小 128，学习率 1e-3。\n"
    )

    def _scan(self, **kw):
        defaults = dict(
            formulas=["f = r + a * (d - r)"],
            ablations=[{"component": "重建偏差", "metric": "F1", "baseline": 0.80,
                        "variant": 0.86, "higher_is_better": True, "source": "Table 2"}],
            evidence_blocks=["[E1] The first-pass reconstruction error is fed back as attention."],
            title="测试方法",
        )
        defaults.update(kw)
        return scan_method_innovation(self.TEXT, **defaults)

    def test_primary_candidate_features_and_evidence(self):
        rep = self._scan()
        assert rep["ok"] and rep["advisory_only"] is True
        top = rep["candidates"][0]
        assert top["level"] == "primary" and top["id"] == "INN1"
        assert "反馈" in top["sentence"]
        assert top["evidence_ids"] == ["E1"]
        assert top["evidence_present"]["E1"] is True
        assert "反馈/迭代" in top["mechanisms"]
        assert "novelty" in top["cues"] and "contrast" in top["cues"]
        assert any("提出" in c or len(c) > 0 for c in top["cues"]["novelty"])
        assert any("不同" in c for c in top["cues"]["contrast"])

    def test_ablation_delta_attached_with_exact_numbers(self):
        rep = self._scan()
        top = rep["candidates"][0]
        assert len(top["ablations"]) == 1
        ab = top["ablations"][0]
        assert ab["component"] == "重建偏差"
        assert ab["delta"] == pytest.approx(0.06)
        assert ab["relative_percent"] == pytest.approx(7.5)
        assert ab["improved"] is True
        assert rep["decisive"]["operation"]["ablation_support"][0]["metric"] == "F1"

    def test_unmatched_ablation_not_used_and_reported(self):
        rep = self._scan(ablations=[{"component": "位置编码", "metric": "F1",
                                     "baseline": 0.80, "variant": 0.81}])
        assert rep["ablations"][0]["unmatched"] is True
        assert not rep["candidates"][0]["ablations"]
        assert any("位置编码" in c and "未匹配" in c for c in rep["cautions"])
        assert rep["decisive"]["operation"]["ablation_support"] == []

    def test_invalid_ablation_raises(self):
        with pytest.raises(ValueError, match="baseline"):
            self._scan(ablations=[{"component": "反馈", "metric": "F1", "baseline": "x", "variant": 0.8}])

    def test_effect_claim_without_ablation_gets_caution(self):
        rep = scan_method_innovation(
            "与常规做法不同，本文提出的反馈机制显著提升了 F1。", formulas=[], ablations=[],
        )
        top = rep["candidates"][0]
        assert any("效果断言" in c for c in top["cautions"])
        assert any("没有匹配到可核对的改善数值" in c for c in rep["cautions"])

    def test_evidence_anchor_missing_adds_caution(self):
        rep = scan_method_innovation("本文提出一种新的门控机制，显著提升性能。", formulas=[], ablations=[])
        top = rep["candidates"][0]
        assert top["evidence_ids"] == []
        assert any("未绑定 [E*]" in c for c in top["cautions"])
        assert rep["decisive"]["operation"]["evidence_status"] == "unverified_claim"

    def test_priority_wording_flagged(self):
        rep = scan_method_innovation("本文首次提出该方法 [E1]。", formulas=[],
                                     evidence_blocks=["[E1] text"], ablations=[])
        assert any("首创" in c for c in rep["candidates"][0]["cautions"])

    def test_formula_only_candidate_when_text_has_no_formula_match(self):
        rep = scan_method_innovation("我们使用一个简单的线性组合模块。", formulas=["f = r + a * (d - r)"])
        formulas = [c for c in rep["candidates"] if c["kind"] == "formula"]
        assert len(formulas) == 1
        assert formulas[0]["formula_refs"][0]["mechanism"] == "residual_gate"
        assert any("来自公式结构" in c for c in formulas[0]["cautions"])

    def test_formula_parse_failure_is_warning_not_crash(self):
        rep = scan_method_innovation("本文提出一种新的门控机制。", formulas=["a.b + 1"])
        assert rep["formula_warnings"] and "无法解析" in rep["formula_warnings"][0]
        assert rep["ok"]

    def test_omit_routine_details(self):
        rep = self._scan()
        items = [o["item"] for o in rep["omit"]]
        assert any("AdamW" in item for item in items)
        assert all("学习率" in o["reason"] or "常规" in o["reason"] for o in rep["omit"])

    def test_method_graph_and_feedback_edge(self):
        text = ("与常规方法不同，本文提出一种新的门控机制并共享参数 [E1]。\n"
                "此外，不同于单遍做法，第二遍注意力使用重建偏差做反馈迭代 [E2]。\n")
        rep = scan_method_innovation(text, formulas=[], evidence_blocks=["[E1] a", "[E2] b"])
        graph = rep["method_graph"]
        assert graph["derived_by_rule"] is True
        assert [n["id"] for n in graph["nodes"]] == ["N1", "N2"]
        assert graph["nodes"][0]["emphasis"] == "primary"
        kinds = [(e["from"], e["to"], e["kind"]) for e in graph["edges"]]
        assert ("N1", "N2", "data") in kinds
        assert ("N2", "N1", "feedback") in kinds

    def test_empty_text_or_no_candidates(self):
        with pytest.raises(ValueError, match="不能为空"):
            scan_method_innovation("   ")
        rep = scan_method_innovation("这里只描述数据集划分与评价指标。")
        assert rep["ok"] is False and rep["candidates"] == []
        assert any("未发现达到阈值" in c for c in rep["cautions"])

    def test_markdown_report_sections_and_boundary(self):
        rep = export_innovation_scan(self.TEXT, formulas=["f = r + a * (d - r)"],
                                     ablations=[{"component": "重建偏差", "metric": "F1",
                                                 "baseline": 0.80, "variant": 0.86}],
                                     evidence_blocks=["[E1] text"])
        md = rep["report_md"]
        for heading in ("## 一句话主线", "## 候选创新点", "## 方法图草稿",
                        "## 可移入图注/备注的常规细节", "## 成品图复核问题", "## 诚实边界"):
            assert heading in md
        assert "advisory only" in md and "不判断新颖性" in md
        assert "F1" in md and "0.8" in md and "0.86" in md


class TestMethodDrawCLI:
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "app.cli", *args],
            cwd=BACKEND_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    def test_formula_figure_cli_writes_svg_and_json(self, tmp_path):
        svg = tmp_path / "fig.svg"
        meta = tmp_path / "meta.json"
        cap = tmp_path / "cap.md"
        res = self._run("formula-figure", "--formula", "f = r + a * (d - r)",
                        "--values", "r=0.25; d=0.85; a=0.4",
                        "--out", str(svg), "--json-out", str(meta), "--caption-out", str(cap))
        assert res.returncode == 0, res.stderr
        assert "<svg" in svg.read_text(encoding="utf-8")
        data = json.loads(meta.read_text(encoding="utf-8"))
        assert data["mechanism"] == "residual_gate"
        assert data["example"]["result"] == pytest.approx(0.49)
        assert "机制示意" in cap.read_text(encoding="utf-8")

    def test_formula_figure_cli_bad_gate_returns_2(self):
        res = self._run("formula-figure", "--formula", "f = r + a * (d - r)",
                        "--values", "r=0.2; d=0.8; a=1.5")
        assert res.returncode == 2
        assert "门控" in (res.stderr + res.stdout)

    def test_innovation_scan_cli_writes_report(self, tmp_path):
        method = tmp_path / "method.md"
        method.write_text("与常规方法不同，本文提出误差反馈并提升 F1 [E1]。\n训练使用 AdamW 优化器。",
                          encoding="utf-8")
        abl = tmp_path / "abl.json"
        abl.write_text(json.dumps([{"component": "误差反馈", "metric": "F1",
                                    "baseline": 0.8, "variant": 0.86}], ensure_ascii=False),
                       encoding="utf-8")
        out = tmp_path / "scan.json"
        md = tmp_path / "scan.md"
        res = self._run("innovation-scan", "--input", str(method), "--ablations", str(abl),
                        "--out", str(out), "--report-md", str(md))
        assert res.returncode == 0, res.stderr
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["ok"] and data["candidates"][0]["level"] == "primary"
        assert "## 候选创新点" in md.read_text(encoding="utf-8")

    def test_innovation_scan_cli_requires_text(self):
        res = self._run("innovation-scan", "--text", "   ")
        assert res.returncode == 2


class TestMethodDrawAPI:
    @pytest.fixture
    def client(self):
        with TestClient(create_app()) as c:
            yield c

    def test_formula_figure_endpoint(self, client):
        res = client.post("/api/v1/workflow/formula-figure", json={
            "formula": "y = λx + (1−λ)c",
            "values": {"λ": 0.25, "x": 0.8, "c": 0.4},
            "title": "加权更新",
        })
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["mechanism"] == "weighted_update"
        assert data["example"]["result"] == pytest.approx(0.5)
        assert "<svg" in data["svg"] and len(data["sha256"]) == 64

    def test_formula_figure_endpoint_invalid_returns_error(self, client):
        res = client.post("/api/v1/workflow/formula-figure", json={
            "formula": "f = r + a * (d - r)", "values": {"r": 0.2, "d": 0.8, "a": 2.0},
        })
        assert res.status_code == 422
        assert "门控" in res.json()["error"]["details"]["error"]

    def test_innovation_scan_endpoint(self, client):
        res = client.post("/api/v1/workflow/innovation-scan", json={
            "method_text": "与常规做法不同，本文提出反馈机制并提升性能 [E1]。",
            "formulas": ["f = r + a * (d - r)"],
            "evidence_blocks": ["[E1] evidence text"],
            "ablations": [{"component": "反馈", "metric": "F1", "baseline": 0.7, "variant": 0.8}],
        })
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ok"] and data["candidates"][0]["level"] == "primary"
        assert data["candidates"][0]["ablations"][0]["delta"] == pytest.approx(0.1)
        assert data["decisive"]["operation"]["evidence_status"] == "anchored"

    def test_innovation_scan_endpoint_empty_text_returns_422(self, client):
        res = client.post("/api/v1/workflow/innovation-scan", json={"method_text": "   "})
        assert res.status_code == 422
