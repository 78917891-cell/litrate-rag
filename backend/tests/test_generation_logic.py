"""生成层逻辑测试：证据预算、引用解析、降级组装。"""
from app.schemas.chat import Citation, Evidence
from app.services.generation import (
    Prepared,
    _compose_degraded_answer,
    _evidence_detail,
    _fit_budget,
    parse_citations,
)
from app.domain.entities import ElementType


def _ev(ref: str, text: str, etype: str = "text") -> Evidence:
    return Evidence(
        evidence_id=ref,
        citation_ref=ref,
        paper_id="p1",
        paper_title="T",
        element_type=etype,
        page=1,
        text=text,
    )


class TestFitBudget:
    def test_under_budget_keeps_all(self):
        blocks = ["[E1] 短证据", "[E2] 短证据"]
        kept, omitted, compressed = _fit_budget(blocks, 10000)
        assert kept == blocks and omitted == 0 and compressed == 0

    def test_over_budget_compresses_then_drops(self):
        """放不下的先压缩成摘要，压缩后仍超才丢弃。"""
        blocks = [f"[E{i}] " + "内容" * 100 for i in range(1, 7)]
        kept, omitted, compressed = _fit_budget(blocks, 300)
        # 头部证据整块保留，且编号不重排
        assert kept[0].startswith("[E1]")
        refs = [b.split("]")[0] + "]" for b in kept if b.startswith("[E")]
        assert refs == sorted(refs, key=lambda r: int(r[2:-1]))
        # 系统提示说明缺口构成
        assert "另有" in kept[-1] and "未完整给出" in kept[-1]
        assert omitted + compressed == len(blocks) - (len(kept) - 1)

    def test_compressed_block_keeps_header_and_marker(self):
        blocks = ["[E1] " + "x" * 4000, "[E2] " + "y" * 4000]
        kept, _, compressed = _fit_budget(blocks, 400)
        if compressed:
            short = next(b for b in kept if b.startswith("[E2]"))
            assert short.startswith("[E2]")  # 来源行保留
            assert "仅保留摘要" in short  # 明确标注被压缩
            assert len(short) < len(blocks[1])

    def test_always_keeps_first(self):
        blocks = ["[E1] " + "x" * 5000, "[E2] short"]
        kept, _, _ = _fit_budget(blocks, 10)
        assert kept[0].startswith("[E1]")

    def test_zero_budget_disables(self):
        blocks = ["a", "b"]
        assert _fit_budget(blocks, 0) == (blocks, 0, 0)

    def test_numbering_preserved(self):
        """编号不重排——[E*] 引用必须与前端证据列表一一对应。"""
        blocks = [f"[E{i}] " + "内容" * 100 for i in range(1, 7)]
        kept, _, _ = _fit_budget(blocks, 300)
        refs = [b.split("]")[0] + "]" for b in kept if b.startswith("[E")]
        assert refs == sorted(refs, key=lambda r: int(r[2:-1]))


class TestEvidenceDetail:
    def test_detail_reports_tokens_and_omitted(self):
        blocks = ["[E1] " + "内容" * 50]
        d = _evidence_detail([_ev("[E1]", "x")], blocks, 0)
        assert "1 条证据" in d and "tokens" in d
        d2 = _evidence_detail([_ev("[E1]", "x")], blocks, 3, 2)
        assert "省略 3 条" in d2 and "2 条压缩" in d2


class TestCitations:
    def test_extracts_refs_in_order(self):
        evs = [_ev("[E1]", "a"), _ev("[E2]", "b"), _ev("[E3]", "c")]
        cits = parse_citations(evs, "结论一 [E2]，结论二 [E1]，再看 [E2]。")
        assert [c.ref for c in cits] == ["[E2]", "[E1]"]  # 按出现顺序去重
        assert all(isinstance(c, Citation) for c in cits)

    def test_no_refs_falls_back_to_all(self):
        evs = [_ev("[E1]", "a"), _ev("[E2]", "b")]
        cits = parse_citations(evs, "没有任何引用的回答")
        assert len(cits) == 2

    def test_unknown_ref_ignored(self):
        evs = [_ev("[E1]", "a")]
        assert parse_citations(evs, "幻觉引用 [E9]") == []


class TestDegradedAnswer:
    def test_degraded_marks_non_model_output(self):
        p = Prepared(question="q", rewritten="q", evidences=[_ev("[E1]", "证据内容")])
        text = _compose_degraded_answer(p)
        assert "非大模型生成" in text
        assert "[E1]" in text and "证据内容"[:4] in text

    def test_empty_evidence_still_structured(self):
        p = Prepared(question="q", rewritten="q")
        text = _compose_degraded_answer(p)
        assert "命中证据" in text  # 结构完整，不崩


class TestDegradedFormulaDelimiters:
    """公式必须带 $$ 定界符，否则前端 KaTeX 不渲染。

    回归背景：曾经只在前端接了 KaTeX，后端却吐裸 LaTeX，
    结果"公式渲染"在页面上是假的——一条都没渲染出来。
    """

    def _ev_formula(self, text="L = Σ_i λ_i || f(x) - φ(x) ||^2_2", latex="", etype="formula"):
        return Evidence(
            evidence_id="E1",
            citation_ref="[E1]",
            paper_id="p1",
            paper_title="T",
            element_type=etype,
            page=2,
            text=text,
            latex=latex,
        )

    def test_formula_is_wrapped_in_display_delimiters(self):
        p = Prepared(question="q", rewritten="q", evidences=[self._ev_formula()])
        text = _compose_degraded_answer(p)
        assert "$$L = Σ_i λ_i" in text, f"公式未加定界符：{text}"

    def test_latex_field_takes_precedence(self):
        p = Prepared(question="q", rewritten="q",
                     evidences=[self._ev_formula(text="原文形态", latex=r"\Sigma_i \lambda_i")])
        text = _compose_degraded_answer(p)
        assert r"$$\Sigma_i \lambda_i$$" in text
        assert "原文形态" not in text

    def test_plain_text_evidence_not_wrapped(self):
        """普通正文不能误加定界符——否则正文里的 $ 会被当公式吃掉。"""
        p = Prepared(question="q", rewritten="q",
                     evidences=[self._ev_formula(text="方法部分说明文字", etype="text")])
        text = _compose_degraded_answer(p)
        assert "$$" not in text
        assert "方法部分说明文字" in text

    def test_element_type_formula_without_latex_falls_back_to_text(self):
        p = Prepared(question="q", rewritten="q",
                     evidences=[self._ev_formula(text="x^2 + y^2", latex="")])
        text = _compose_degraded_answer(p)
        assert "$$x^2 + y^2$$" in text

    def test_empty_formula_body_not_wrapped(self):
        """空公式别产出 $$ $$ 这种空壳。"""
        p = Prepared(question="q", rewritten="q", evidences=[self._ev_formula(text="", latex="")])
        text = _compose_degraded_answer(p)
        assert "$$" not in text
