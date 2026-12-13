"""RCS 语境化摘要与相关度 cutoff 测试（借鉴 paper-qa，见 pipelines/contextual_summary.py）。

覆盖三类不变量：
1. 摘要里的句子必须是**原文子串**——这是 citation_check 逐字校验能继续成立的前提；
2. cutoff 默认 1.0 时一条都不裁（与 paper-qa 默认一致），调高才裁，且裁空时守底留 1 条；
3. 裁剪只减条目、**不改 [E*] 编号**，与 _fit_budget / _grade_evidences 的既有约定一致。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.pipelines.contextual_summary import (
    SCORE_CEIL,
    SCORE_FLOOR,
    extract_key_sentences,
    score_block,
    select_summaries,
    split_sentences,
    summarize_blocks,
    summary_line,
)
from app.schemas.chat import Evidence, StageInfo
from app.services.generation import GenerationService, _compose_degraded_answer

Q = "图像分割准确率"


def _block(ref: str, body: str) -> str:
    """造一条与 _evidence_block 同构的证据块：首行是来源定位，正文在第二行。"""
    return f"[E{ref}] 来源：论文《T》第 1 页（正文）\n原文：{body}"


def _ev(ref: str, text: str = "证据原文") -> Evidence:
    return Evidence(
        evidence_id=ref, citation_ref=f"[{ref}]", text=text, paper_id="p1", element_type="text"
    )


def _service(**overrides):
    settings = dict(
        CONTEXTUAL_SUMMARY_ENABLED=True,
        CONTEXTUAL_SUMMARY_MAX_SENTENCES=2,
        EVIDENCE_RELEVANCE_CUTOFF=SCORE_FLOOR,
        ANSWER_MAX_SOURCES=0,
    )
    settings.update(overrides)
    container = SimpleNamespace(
        settings=SimpleNamespace(**settings),
        llm=SimpleNamespace(is_stub=True),
        devlog=SimpleNamespace(record=lambda *a, **kw: None),
    )
    return GenerationService(container)  # type: ignore[arg-type]


# --------------------------------------------------------------- 分句与打分
def test_split_sentences_keeps_three_long_sentences():
    # 每句都要 ≥ MIN_SENTENCE_CHARS(12)，否则会被当碎片丢掉
    text = "第一句写得足够长可以留下。第二句也足够长可以留下！第三句同样写得足够长可以留下吗？"
    assert len(split_sentences(text)) == 3


def test_split_sentences_drops_too_short_fragments():
    # MIN_SENTENCE_CHARS = 12：短片段切出来也没有信息量，直接丢
    assert split_sentences("短。") == []


def test_score_is_exactly_ceiling_input_when_block_repeats_question():
    # 覆盖率 1.0 → raw = 0.75×1.0 = 0.75 → score = 1 + 9×0.75 = 7.75（可手算复核）
    score, coverage, anchor_hit = score_block(Q, _block("1", Q))
    assert coverage == 1.0
    assert score == 7.75
    assert anchor_hit is False


def test_zero_overlap_scores_exactly_the_floor():
    # 覆盖率 0 → 正好等于默认 cutoff，所以「默认不裁任何证据」
    score, coverage, _ = score_block(Q, _block("1", "量子纠缠实验与天体物理观测。"))
    assert coverage == 0.0
    assert score == SCORE_FLOOR == 1.0


def test_score_never_exceeds_ceiling():
    score, _, _ = score_block(Q, _block("1", f"{Q} {Q} 3 图3"))
    assert score <= SCORE_CEIL


def test_figure_anchor_detected_in_english_question():
    _, _, hit = score_block("What does Figure 3 show?", _block("1", "Figure 3 shows the pipeline."))
    assert hit is True


def test_figure_anchor_detected_in_chinese_question():
    # "图3的架构" 里 3 后面是汉字（也算 \w），用 \b 收尾会命中失败——这里锁死改用 (?!\d)
    _, _, hit = score_block("图3的架构是什么？", _block("1", "图3的总体架构如下。"))
    assert hit is True


def test_figure_anchor_does_not_leak_to_shorter_number():
    # 问 图3 不该命中 图30
    _, _, hit = score_block("图3的架构是什么？", _block("1", "图30的附录说明了别的实验。"))
    assert hit is False


# ------------------------------------------------- 关键句必须是原文子串（硬约束）
def test_key_sentences_are_verbatim_substrings_of_the_source():
    body = (
        "本文提出一种轻量的多尺度适配器。"
        "该方法在图像分割任务上把准确率提升到 92.4%。"
        "附录讨论了失败样例。"
    )
    block = _block("1", body)
    picked = extract_key_sentences(Q, block, max_sentences=2)
    assert picked, "至少要挑出一句，否则 RCS 对排序没有贡献"
    for sentence in picked:
        # 只要有一句被改写过措辞，citation_check 的逐字校验就会全线失效
        assert sentence in block


def test_key_sentences_fall_back_to_first_sentence_without_overlap():
    block = _block("1", "第一句讲别的方向，与问题无关。第二句同样无关。")
    picked = extract_key_sentences(Q, block, max_sentences=2)
    assert len(picked) == 1
    assert picked[0] in block


def test_key_sentences_empty_when_disabled():
    assert extract_key_sentences(Q, _block("1", Q), max_sentences=0) == ()


# ------------------------------------------------------------------ 筛选
def test_default_cutoff_keeps_every_evidence():
    blocks = [_block("1", Q), _block("2", "量子纠缠实验与天体物理观测。")]
    summaries = summarize_blocks(Q, blocks)
    kept, report = select_summaries(summaries, cutoff=SCORE_FLOOR)
    assert kept == [0, 1]
    assert report["dropped"] == []
    assert report["floor_applied"] is False


def test_cutoff_drops_low_score_evidence_and_sorts_by_score():
    blocks = [
        _block("1", "我们报告了准确率。"),      # 部分覆盖，分低
        _block("2", "量子纠缠实验与天体物理观测。"),  # 零覆盖，1.0 分
        _block("3", Q),                          # 全覆盖，7.75 分
    ]
    summaries = summarize_blocks(Q, blocks)
    kept, report = select_summaries(summaries, cutoff=5.0)
    assert kept == [2]
    assert [d["ref"] for d in report["dropped"]] == ["E1", "E2"]
    assert [d["score"] for d in report["dropped"]] == sorted(
        [d["score"] for d in report["dropped"]], reverse=True
    )


def test_all_below_cutoff_keeps_best_one_and_flags_floor():
    # 阈值拉到顶时若不守底，RCS 自己就造出「预算裁空 → 整题拒答」的 P16 失败模式
    blocks = [_block("1", "我们报告了准确率。"), _block("2", "量子纠缠实验。")]
    summaries = summarize_blocks(Q, blocks)
    kept, report = select_summaries(summaries, cutoff=SCORE_CEIL)
    assert len(kept) == 1
    assert kept == [0]  # 0 号分更高
    assert report["floor_applied"] is True
    assert summary_line(report).endswith("全部低于 cutoff，守底保留最高分 1 条")


def test_max_sources_trims_selection_and_reports_reordered():
    blocks = [_block("1", "我们报告了准确率。"), _block("2", Q)]
    summaries = summarize_blocks(Q, blocks)
    kept, report = select_summaries(summaries, cutoff=SCORE_FLOOR, max_sources=1)
    assert kept == [1]
    assert report["reordered"] is True  # 最优证据原本排在最后


def test_summary_line_shows_cutoff_and_max_sources():
    summaries = summarize_blocks(Q, [_block("1", Q)])
    _, report = select_summaries(summaries, cutoff=1.0, max_sources=6)
    line = summary_line(report)
    assert "rcs-lex-v1" in line
    assert "cutoff=1.0" in line and "max_sources=6" in line


# --------------------------------------------------------- 服务层接入（不改编号）
def _three_blocks():
    """三条分档明确的证据：E3 全覆盖(7.75) > E1 部分覆盖(3.60) > E2 零覆盖(1.00)。

    正文都写够 12 字以上，否则 split_sentences 会把整块当碎片丢掉、抽不出关键句。
    """
    return [
        _block("1", "我们报告了准确率，但没有给出具体数据集与设置。"),
        _block("2", "量子纠缠实验与天体物理观测完全无关。"),
        _block("3", "图像分割准确率在公开数据集上达到最好。"),
    ]


def test_apply_keeps_original_refs_when_reordering():
    service = _service()
    blocks = _three_blocks()
    evidences = [_ev("E1"), _ev("E2"), _ev("E3")]
    stages: list[StageInfo] = []
    new_evs, new_blocks, report, key_sents = service._apply_contextual_summary(
        Q, evidences, blocks, stages
    )
    # 分数降序：E3 最优、E1 次之、E2 最差；但编号必须还是原来的 E1/E3/E2
    assert [e.citation_ref for e in new_evs] == ["[E3]", "[E1]", "[E2]"]
    assert [b.split("\n")[0][:4] for b in new_blocks] == ["[E3]", "[E1]", "[E2]"]
    assert report["kept"] == ["E3", "E1", "E2"]
    assert key_sents["E3"]  # 有原文关键句可审计
    assert any(s.name == "contextual_summary" for s in stages)


def test_apply_respects_cutoff():
    service = _service(EVIDENCE_RELEVANCE_CUTOFF=5.0)
    stages: list[StageInfo] = []
    new_evs, new_blocks, report, _ = service._apply_contextual_summary(
        Q, [_ev("E1"), _ev("E2"), _ev("E3")], _three_blocks(), stages
    )
    assert [e.citation_ref for e in new_evs] == ["[E3]"]
    assert len(new_blocks) == 1
    assert {d["ref"] for d in report["dropped"]} == {"E1", "E2"}


def test_apply_respects_max_sources():
    service = _service(ANSWER_MAX_SOURCES=2)
    stages: list[StageInfo] = []
    new_evs, _, _, _ = service._apply_contextual_summary(
        Q, [_ev("E1"), _ev("E2"), _ev("E3")], _three_blocks(), stages
    )
    assert [e.citation_ref for e in new_evs] == ["[E3]", "[E1]"]


def test_apply_out_of_range_cutoff_is_rejected_by_config_not_silently_ignored():
    with pytest.raises(ValidationError):
        Settings(EVIDENCE_RELEVANCE_CUTOFF=0.5)
    with pytest.raises(ValidationError):
        Settings(ANSWER_MAX_SOURCES=21)


def test_apply_disabled_keeps_everything():
    service = _service(CONTEXTUAL_SUMMARY_ENABLED=False)
    blocks = _three_blocks()
    evidences = [_ev("E1"), _ev("E2"), _ev("E3")]
    stages: list[StageInfo] = []
    new_evs, new_blocks, report, _ = service._apply_contextual_summary(
        Q, evidences, blocks, stages
    )
    assert new_evs == evidences and new_blocks == blocks
    assert report["skipped"] is True
    assert "跳过" in stages[0].detail


def test_apply_keeps_trailing_system_hint_block():
    # _fit_budget 余额不足时会在末尾追加一条 [系统提示]（无 [E*]），不能被 RCS 顺手丢掉
    hint = "[系统提示] 另有 1 条未完整给出；如当前证据不足以回答问题，请明确说明。"
    service = _service()
    stages: list[StageInfo] = []
    new_evs, new_blocks, _, _ = service._apply_contextual_summary(
        Q, [_ev("E1"), _ev("E2"), _ev("E3")], [*_three_blocks(), hint], stages
    )
    assert new_blocks[-1] == hint
    assert len(new_evs) == 3


def test_apply_without_evidence_skips_and_does_not_refuse():
    service = _service()
    stages: list[StageInfo] = []
    new_evs, new_blocks, report, _ = service._apply_contextual_summary(Q, [], [], stages)
    assert new_evs == [] and new_blocks == []
    assert report["skipped"] is True


def test_degraded_answer_uses_citation_ref_not_position():
    # 裁剪后编号会有空洞（E1、E3）；按位置重新数会打出 E2，前端点开就对不上
    prepared = SimpleNamespace(
        evidences=[_ev("E1", "证据一"), _ev("E3", "证据三")],
        refused=False,
        refusal_reason="",
    )
    text = _compose_degraded_answer(prepared)
    assert "- [E1] " in text
    assert "- [E3] " in text
    assert "- [E2] " not in text
