"""评测指标函数测试（Recall@k / Precision@k / MRR@k / Hit@k / nDCG@k /
Faithfulness / Answer Relevancy / 引用准确率 / 数值保真率）。

这些函数是评测报告数字的来源，本身必须被测试——否则「用评测保证质量」
这句话本身就没有质量保证。
"""
from types import SimpleNamespace

from scripts.evaluate import (
    answer_relevancy,
    citation_accuracy,
    coverage_ratio,
    faithfulness,
    hit_at_k,
    mrr_at_k,
    ndcg_at_k,
    numeric_fidelity,
    numeric_tokens,
    precision_at_k,
    recall_at_k,
    split_sentences,
)

PAPER = {"multi-scale": "p1", "token merging": "p2"}


def _paper_id_of_hint(hint):
    for k, v in PAPER.items():
        if hint and hint.lower() in k:
            return v
    raise KeyError(hint)


def _ev(paper_id: str, etype: str = "text", page: int = 1, text: str = "", figure_no: str = ""):
    return SimpleNamespace(
        paper_id=paper_id, element_type=etype, page=page, text=text, figure_no=figure_no,
        html="", vlm_note="", citation_ref="[E1]",
    )


class TestRecall:
    def test_full_hit(self):
        evs = [_ev("p1", text="Our contributions are threefold")]
        exp = [{"paper_hint": "Multi-Scale", "element_type": "text", "keywords": ["contributions"]}]
        assert recall_at_k(evs, exp, _paper_id_of_hint, 6) == 1.0

    def test_miss_on_wrong_page(self):
        evs = [_ev("p1", page=2, text="contributions")]
        exp = [{"paper_hint": "Multi-Scale", "element_type": "text", "page": 1, "keywords": ["contributions"]}]
        assert recall_at_k(evs, exp, _paper_id_of_hint, 6) == 0.0

    def test_miss_on_wrong_type(self):
        evs = [_ev("p1", etype="figure", text="contributions figure")]
        exp = [{"paper_hint": "Multi-Scale", "element_type": "text", "keywords": ["contributions"]}]
        assert recall_at_k(evs, exp, _paper_id_of_hint, 6) == 0.0

    def test_partial_keywords_miss(self):
        evs = [_ev("p1", text="contributions only")]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions", "scale-aware"]}]
        assert recall_at_k(evs, exp, _paper_id_of_hint, 6) == 0.0

    def test_respects_top_k(self):
        evs = [_ev("p1", text="no match")] * 5 + [_ev("p1", text="contributions")]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        assert recall_at_k(evs, exp, _paper_id_of_hint, 6) == 1.0
        assert recall_at_k(evs, exp, _paper_id_of_hint, 3) == 0.0  # 第 6 位超出 k=3

    def test_cross_paper_both_required(self):
        evs = [_ev("p1", text="contributions")]
        exp = [
            {"paper_hint": "Multi-Scale", "keywords": ["contributions"]},
            {"paper_hint": "Token Merging", "keywords": ["contributions"]},
        ]
        assert recall_at_k(evs, exp, _paper_id_of_hint, 6) == 0.5


class TestNdcg:
    def test_first_position_scores_higher(self):
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        top = [_ev("p1", text="contributions"), _ev("p1", text="other")]
        low = [_ev("p1", text="other"), _ev("p1", text="contributions")]
        assert ndcg_at_k(top, exp, _paper_id_of_hint, 6) > ndcg_at_k(low, exp, _paper_id_of_hint, 6)

    def test_no_hit_zero(self):
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["zzz"]}]
        assert ndcg_at_k([_ev("p1", text="contributions")], exp, _paper_id_of_hint, 6) == 0.0

    def test_perfect_is_one(self):
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["a"]}]
        assert ndcg_at_k([_ev("p1", text="a")], exp, _paper_id_of_hint, 6) == 1.0


class TestPrecisionMrrHit:
    """DeepTutor kb eval 口径补齐的三项检索指标，期望值全部手工核算。"""

    def test_precision_counts_relevant_share_of_top_k(self):
        evs = [
            _ev("p1", text="contributions are here"),
            _ev("p1", text="unrelated noise"),
            _ev("p1", text="another unrelated line"),
        ]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        # top-3 里只有第 1 条相关：1 / 3
        assert precision_at_k(evs, exp, _paper_id_of_hint, 3) == 1.0 / 3.0
        # 只看 top-1 时相关占比为 1 / 1
        assert precision_at_k(evs, exp, _paper_id_of_hint, 1) == 1.0

    def test_precision_wrong_paper_is_not_relevant(self):
        evs = [_ev("p2", text="contributions")]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        assert precision_at_k(evs, exp, _paper_id_of_hint, 5) == 0.0

    def test_mrr_uses_first_relevant_rank(self):
        evs = [
            _ev("p1", text="no match"),
            _ev("p1", text="contributions here"),
            _ev("p1", text="contributions again"),
        ]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        # 首次命中在第 2 位：1 / 2（不能因为第 3 位也命中就算 1 / 2 + 1 / 3）
        assert mrr_at_k(evs, exp, _paper_id_of_hint, 5) == 0.5

    def test_mrr_respects_k_and_zero_on_miss(self):
        evs = [_ev("p1", text="no match")] * 5 + [_ev("p1", text="contributions")]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        assert mrr_at_k(evs, exp, _paper_id_of_hint, 5) == 0.0
        assert mrr_at_k(evs, exp, _paper_id_of_hint, 6) == 1.0 / 6.0

    def test_hit_is_binary_and_respects_k(self):
        evs = [_ev("p1", text="irrelevant"), _ev("p1", text="contributions")]
        exp = [{"paper_hint": "Multi-Scale", "keywords": ["contributions"]}]
        assert hit_at_k(evs, exp, _paper_id_of_hint, 1) == 0.0
        assert hit_at_k(evs, exp, _paper_id_of_hint, 2) == 1.0

    def test_empty_expected_is_perfect_by_convention(self):
        evs = [_ev("p1", text="anything")]
        assert precision_at_k(evs, [], _paper_id_of_hint, 3) == 1.0
        assert mrr_at_k(evs, [], _paper_id_of_hint, 3) == 1.0
        assert hit_at_k(evs, [], _paper_id_of_hint, 3) == 1.0


class TestAnswerRelevancy:
    def test_question_tokens_covered(self):
        score = answer_relevancy(
            "What module reduces parameters?",
            "The adapter module reduces parameters in each layer.",
        )
        # 问题实词：what(停用词?) / module / reduces / parameters
        # STOPWORDS 未含 what，因此集合为 {what, module, reduces, parameters}，
        # 答案覆盖 module / reduces / parameters 三个，what 未出现：3 / 4
        assert score == 0.75

    def test_off_topic_answer_scores_zero(self):
        assert answer_relevancy("损失函数 如何 设计", "今天天气很好适合散步") == 0.0

    def test_empty_question_is_perfect_by_convention(self):
        assert answer_relevancy("", "anything") == 1.0


class TestFaithfulness:
    def test_supported_sentence_counts(self):
        answer = "The adapter projects features into a low-dimensional bottleneck."
        evidence = "the adapter projects it into a low-dimensional bottleneck"
        score, n = faithfulness(answer, evidence)
        assert n == 1 and score == 1.0

    def test_unsupported_sentence_fails(self):
        answer = "We achieve 99.9 percent accuracy on ImageNet with zero parameters."
        evidence = "the adapter projects features"
        score, _ = faithfulness(answer, evidence)
        assert score == 0.0

    def test_headings_and_short_lines_skipped(self):
        answer = "## 标题\n> 引用块\n- 短项\n正常长度的句子包含足够的词条用于判断 yes indeed"
        _, n = faithfulness(answer, "正常长度的句子包含足够的词条用于判断 yes indeed")
        assert n == 1

    def test_empty_answer(self):
        assert faithfulness("", "evidence") == (1.0, 0)


class TestCitationAccuracy:
    def test_relevant_citation_passes(self):
        ev = _ev("p1", text="the adapter uses cross-attention with 4 heads")
        answer = "The module uses cross-attention [E1]."
        assert citation_accuracy(answer, [], [ev]) == 1.0

    def test_irrelevant_citation_fails(self):
        ev = _ev("p1", text="the adapter uses cross-attention")
        answer = "Training took three days on eight GPUs [E1]."
        assert citation_accuracy(answer, [], [ev]) == 0.0

    def test_uncited_sentence_ignored(self):
        ev = _ev("p1", text="adapter cross-attention")
        answer = "The module uses cross-attention."
        assert citation_accuracy(answer, [], [ev]) == 1.0  # 无引用句不参与计算


class TestNumericFidelity:
    def test_numbers_found_in_evidence(self):
        assert numeric_fidelity("mIoU 48.7 and 2.1M params", "mIoU 48.7 2.1M") == 1.0

    def test_hallucinated_number_detected(self):
        assert numeric_fidelity("accuracy 99.9", "accuracy 48.7") == 0.0

    def test_no_numbers_is_perfect(self):
        assert numeric_fidelity("no numbers here", "48.7") == 1.0

    def test_numeric_tokens_extracts(self):
        assert numeric_tokens("a 12 and 3.5 and 99%") == ["12", "3.5", "99"]


class TestSentenceSplit:
    def test_split_on_punctuation(self):
        sents = split_sentences("First sentence here. Second sentence follows! Third one too?")
        assert len(sents) == 3

    def test_markdown_lines_excluded(self):
        sents = split_sentences("## Heading\n- item\nReal content sentence with enough words.")
        assert len(sents) == 1

    def test_coverage_ratio(self):
        assert coverage_ratio("adapter module", "the adapter and module") == 1.0
        assert coverage_ratio("adapter xyz", "the adapter") == 0.5
