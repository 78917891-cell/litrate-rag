"""研读预设模板：定义完整性 + 答案结构注入。"""
from __future__ import annotations

from app.pipelines.prompts import (
    PRESETS,
    build_answer_messages,
    get_preset,
    list_presets,
)


class TestPresetCatalog:
    def test_exactly_six_presets(self):
        assert len(PRESETS) == 6
        ids = {"full_reading", "ablation", "related_work", "pros_cons", "bilingual",
               "nature_reading"}
        assert set(PRESETS.keys()) == ids

    def test_nature_preset_follows_evidence_chain(self):
        p = get_preset("nature_reading")
        assert p is not None
        assert "缺口" in p.prompt and "边界" in p.prompt and "意义" in p.prompt
        addendum = p.answer_addendum
        for role in ("Gap", "Design", "Discovery", "Boundary", "Payoff"):
            assert role in addendum
        assert "may/suggest" in addendum and "does/shows" in addendum

    def test_each_preset_has_required_fields(self):
        for p in PRESETS.values():
            assert p.id and p.label and p.hint
            assert p.prompt.strip()
            assert p.answer_addendum.strip()

    def test_list_presets_exposes_public_fields_only(self):
        items = list_presets()
        assert len(items) == 6
        for it in items:
            assert set(it.keys()) == {"id", "label", "hint", "prompt"}
            assert "answer_addendum" not in it  # 后端内部使用，不外泄

    def test_get_preset_valid_and_invalid(self):
        assert get_preset("ablation").id == "ablation"
        assert get_preset("") is None
        assert get_preset("nope") is None


class TestAnswerAddendum:
    def test_addendum_injected_into_system_message(self):
        msgs = build_answer_messages("问题", ["[E1] 证据"], preset_addendum="本任务额外要求 X")
        system = msgs[0].parts[0].text
        assert "本任务额外要求 X" in system
        assert "本任务额外结构要求" in system

    def test_no_addendum_keeps_plain_system(self):
        msgs = build_answer_messages("问题", ["[E1] 证据"])
        system = msgs[0].parts[0].text
        assert "本任务额外结构要求" not in system

    def test_question_and_evidence_present(self):
        msgs = build_answer_messages("什么是注意力？", ["[E1] 原文"])
        user = msgs[1].parts[0].text
        assert "什么是注意力？" in user
        assert "[E1] 原文" in user
