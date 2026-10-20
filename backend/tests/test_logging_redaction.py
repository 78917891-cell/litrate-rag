"""日志脱敏：密钥不得进入结构化日志。"""
from __future__ import annotations

import json
import logging

from app.core.logging import JsonFormatter, _mask_text, _mask_value


def _format(msg: str, **extra) -> dict:
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__, lineno=1,
        msg=msg, args=(), exc_info=None,
    )
    if extra:
        record.extra_fields = extra
    return json.loads(JsonFormatter().format(record))


class TestMaskValue:
    def test_sensitive_field_name_redacted(self):
        assert _mask_value({"api_key": "sk-abcdef123456"}) == {"api_key": "***"}
        assert _mask_value({"Authorization": "Bearer x"}) == {"Authorization": "***"}

    def test_nested_dict_recursive(self):
        out = _mask_value({"outer": {"token": "abc123456789", "keep": "plain"}})
        assert out["outer"]["token"] == "***"
        assert out["outer"]["keep"] == "plain"

    def test_list_recursive(self):
        out = _mask_value([{"secret": "x"}, {"password": "y"}, "sk-aaaaaaaaaaaa"])
        assert out[0]["secret"] == "***"
        assert out[2] == "***"

    def test_plain_values_untouched(self):
        payload = {"paper_id": "48f9d231", "elapsed_ms": 120, "ok": True, "note": None}
        assert _mask_value(payload) == payload

    def test_key_like_string_value_redacted(self):
        assert _mask_value("sk-0123456789abcdef") == "***"


class TestMaskText:
    def test_sk_style_key(self):
        assert _mask_text("call failed with sk-0123456789abcdef") == "call failed with ***"

    def test_bearer_token(self):
        assert "Bearer" not in _mask_text("header Bearer abcdef123456789")

    def test_plain_message_untouched(self):
        assert _mask_text("dense_recall hits=30") == "dense_recall hits=30"


class TestJsonFormatter:
    def test_message_masked(self):
        payload = _format("auth with sk-0123456789abcdef ok")
        assert "sk-0123456789abcdef" not in payload["msg"]
        assert "***" in payload["msg"]

    def test_extra_fields_masked(self):
        payload = _format("llm call", api_key="sk-0123456789abcdef", model="qwen-plus")
        assert payload["api_key"] == "***"
        assert payload["model"] == "qwen-plus"

    def test_extra_fields_kept_when_clean(self):
        payload = _format("stage done", stage="retrieval", hits=30)
        assert payload["stage"] == "retrieval"
        assert payload["hits"] == 30
