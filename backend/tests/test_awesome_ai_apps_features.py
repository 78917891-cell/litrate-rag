"""awesome-ai-apps 四项借鉴的单元测试：逐句核查 / 结构化答案 / 故障模式扩展 / 护栏评分集。

统一约定（与项目其它增强信号一致）：
- 抽不到就标缺失，绝不猜；无证据标"无从核查"，绝不判幻觉；
- 新增模式与字段均为**增量**，不改变既有归因结果与报告版本。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from app.pipelines.claim_check import (
    CLAIM_CHECK_VERSION,
    STATUS_PARTIAL,
    STATUS_SUPPORTED,
    STATUS_UNVERIFIABLE,
    STATUS_UNSUPPORTED,
    check_claims,
    split_claims,
    to_report as claims_report,
)
from app.pipelines.failure_clinic import CLINIC_VERSION, FAILURE_PATTERNS, diagnose
from app.pipelines.typed_answer import (
    TYPED_ANSWER_VERSION,
    build_typed_answer,
    detect_question_type,
    to_report as fields_report,
)
from app.schemas.chat import ChatResponse

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES_FILE = REPO_ROOT / "backend" / "tests" / "guardrail_cases.json"

BLOCK_A = "[E1] 来源：《论文A》 第 3 页\n本文在 ADE20K 上达到 45.2 mIoU。"
BLOCK_B = "[E2] 来源：《论文A》 第 5 页\n训练使用 8 张 A100 显卡，batch size 为 16。"


# ------------------------------------------------------------------ 逐句核查
class TestClaimCheck:
    def test_version_is_stable(self):
        assert CLAIM_CHECK_VERSION == "claim-lex-v1"

    def test_split_drops_short_and_filler(self):
        answer = "是。综上。本文在 ADE20K 上达到 45.2 mIoU，超过基线 3.1 个点。"
        claims = split_claims(answer)
        # 过短的"是"、纯套话的"综上"被丢弃，只留事实句
        assert len(claims) == 1
        assert "45.2" in claims[0]

    def test_supported_when_text_matches(self):
        report = check_claims("本文在 ADE20K 上达到 45.2 mIoU [E1]。", [BLOCK_A])
        assert report.total == 1
        assert report.supported == 1
        assert report.claims[0].status == STATUS_SUPPORTED
        assert report.claims[0].evidence_id == "E1"
        assert report.ok is True

    def test_number_mismatch_downgrades_to_partial(self):
        # 46.8 不在证据里（证据是 45.2）：词面高度重合，但数值校验不过 → 降为 partial
        report = check_claims("本文在 ADE20K 上达到 46.8 mIoU [E1]。", [BLOCK_A])
        v = report.claims[0]
        assert v.numbers_ok is False
        assert v.status == STATUS_PARTIAL
        assert report.supported == 0

    def test_no_evidence_is_unverifiable_not_hallucination(self):
        report = check_claims("本文提出了一种新的注意力机制，显著提升了精度。", [])
        assert report.unverifiable == 1
        assert report.unsupported == 0
        assert report.claims[0].status == STATUS_UNVERIFIABLE
        # 无从核查 ≠ 幻觉：整体结论必须是 unknown 而不是 False
        assert report.ok is None

    def test_citation_mismatch_flagged(self):
        # 锚点指向 E9（不存在），实际内容来自 E2
        report = check_claims("训练使用 8 张 A100 显卡完成 [E9]。", [BLOCK_B])
        assert report.citation_mismatch == 1
        assert report.claims[0].citation_matched is False

    def test_unrelated_claim_is_unsupported(self):
        report = check_claims("该方法在量子计算领域同样取得了突破性进展。", [BLOCK_A])
        assert report.claims[0].status in {STATUS_UNSUPPORTED, STATUS_PARTIAL}
        assert report.ok is not True

    def test_empty_answer_has_no_claims(self):
        report = check_claims("", [BLOCK_A])
        assert report.total == 0
        assert report.ok is None

    def test_report_carries_counts_and_items(self):
        report = check_claims("本文在 ADE20K 上达到 45.2 mIoU [E1]。训练使用 8 张 A100。", [BLOCK_A, BLOCK_B])
        payload = claims_report(report)
        assert payload["total"] == 2
        assert payload["version"] == CLAIM_CHECK_VERSION
        assert len(payload["claims"]) == 2
        assert payload["coverage"] == round(report.supported / report.total, 4)


# ------------------------------------------------------------------ 结构化答案
class TestTypedAnswer:
    def test_version_is_stable(self):
        assert TYPED_ANSWER_VERSION == "typed-answer-v1"

    def test_detect_metric_dataset_and_general(self):
        assert detect_question_type("这篇论文的 mIoU 是多少") == "metric"
        assert detect_question_type("用了什么数据集") == "dataset"
        assert detect_question_type("帮我总结一下这篇论文") == "general"

    def test_extracts_metric_value_and_dataset(self):
        typed = build_typed_answer("在 ADE20K 上的 mIoU 是多少", "在 ADE20K 上的 mIoU 为 45.2。", [])
        assert typed.qtype == "metric"
        assert typed.fields["metric"].lower() == "miou"
        assert typed.fields["value"] == "45.2"
        assert typed.fields["dataset"].upper() == "ADE20K"
        assert typed.missing == ()
        assert typed.confidence == 1.0
        assert typed.refused is False

    def test_refuses_when_value_missing(self):
        typed = build_typed_answer(
            "这篇论文在 ADE20K 上的 mIoU 是多少",
            "本文取得了较好的结果。",
            [BLOCK_A.replace("45.2 mIoU", "良好效果")],
        )
        assert typed.qtype == "metric"
        assert "value" in typed.missing
        assert typed.refused is True
        assert typed.reason

    def test_dataset_takes_leftmost_occurrence(self):
        typed = build_typed_answer("用了什么数据集", "实验在 COCO 和 ImageNet 上进行。", [])
        assert typed.qtype == "dataset"
        assert typed.fields["dataset"] == "COCO"

    def test_conclusion_requires_explicit_pattern(self):
        typed = build_typed_answer("这篇论文的创新点是什么", "本文提出了一个新的注意力机制。", [])
        assert typed.qtype == "conclusion"
        # 没有"结果表明/证明了/综上"这类结论句式，不硬抽 → 拒答
        assert typed.refused is True

    def test_general_question_never_refuses(self):
        typed = build_typed_answer("帮我总结一下这篇论文", "任意回答。", [])
        assert typed.qtype == "general"
        assert typed.fields == {}
        assert typed.refused is False

    def test_report_shape(self):
        typed = build_typed_answer("用了什么数据集", "实验在 COCO 上进行。", [])
        payload = fields_report(typed)
        assert payload["extractor"] == "regex"
        assert payload["qtype"] == "dataset"
        assert payload["fields"]["dataset"] == "COCO"
        assert "missing" in payload and "sources" in payload


# ------------------------------------------------------------------ 故障模式扩展
class TestClinicExtension:
    def test_patterns_extended_to_sixteen(self):
        assert len(FAILURE_PATTERNS) == 16
        for pid in ("P13", "P14", "P15", "P16"):
            assert pid in FAILURE_PATTERNS
            assert FAILURE_PATTERNS[pid].minimal_fix

    def test_report_version_unchanged(self):
        # 新增模式是增量，报告口径仍为 v1，避免下游与既有断言失效
        assert CLINIC_VERSION == "clinic-v1"

    def test_original_patterns_keep_semantics(self):
        assert FAILURE_PATTERNS["P01"].name == "接地漂移 / 幻觉"
        assert FAILURE_PATTERNS["P07"].name == "工具调用 / 图表证据失配"
        assert diagnose({"error_type": "hallucination"}).primary == "P01"

    def test_p13_evidence_but_perfunctory(self):
        result = diagnose({"error_type": "", "comment": "回复很敷衍，说没有提到，但明明写了"})
        assert result.primary == "P13"

    def test_p14_unit_mismatch(self):
        result = diagnose({"error_type": "", "comment": "单位写错了，应该是 GB 不是 MB"})
        assert result.primary == "P14"

    def test_p15_citation_mismatch(self):
        result = diagnose({"error_type": "", "comment": "引用错编号，张冠李戴"})
        assert result.primary == "P15"

    def test_p16_budget_starved_refusal(self):
        result = diagnose({"error_type": "", "comment": "它直接拒答了，但证据其实够"})
        assert result.primary == "P16"

    def test_explicit_error_type_still_wins(self):
        # 显式标注优先于关键词，扩展不影响这一点
        result = diagnose({"error_type": "figure", "comment": "单位写错了"})
        assert result.primary == "P07"


# ------------------------------------------------------------------ 护栏评分集
class TestGuardrailHarness:
    def test_cases_file_exists_and_covers_three_guards(self):
        payload = json.loads(CASES_FILE.read_text(encoding="utf-8"))
        guards = {c["guard"] for c in payload["cases"]}
        assert guards == {"retrieval", "typed", "claims"}
        for case in payload["cases"]:
            assert case["id"] and case["expect"], case

    def test_all_cases_pass(self):
        spec = importlib.util.spec_from_file_location(
            "eval_guardrails", REPO_ROOT / "backend" / "scripts" / "eval_guardrails.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        payload = json.loads(CASES_FILE.read_text(encoding="utf-8"))
        report = module.evaluate(payload["cases"])
        assert report["failed"] == 0, [i for i in report["items"] if not i["passed"]]
        assert report["total"] == len(payload["cases"])


# ------------------------------------------------------------------ 响应契约
class TestResponseContract:
    def test_chat_response_exposes_new_fields(self):
        resp = ChatResponse(session_id="s", question="q", answer="a")
        assert resp.claims == {}
        assert resp.answer_fields == {}

    def test_fields_are_writable(self):
        resp = ChatResponse(
            session_id="s", question="q", answer="a",
            claims={"total": 1}, answer_fields={"qtype": "metric"},
        )
        assert resp.claims["total"] == 1
        assert resp.answer_fields["qtype"] == "metric"
