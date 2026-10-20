"""查询扩展词典测试。"""
from app.pipelines.lexicon import QUERY_LEXICON, expand_query


class TestExpandQuery:
    def test_no_hit_returns_original(self):
        q = "hello world"
        assert expand_query(q) == (q, [])

    def test_chinese_query_expands_to_english(self):
        expanded, hits = expand_query("这篇论文的核心贡献是什么？")
        assert "contribution" in expanded
        assert "核心贡献" in hits or "贡献" in hits
        assert expanded.startswith("这篇论文的核心贡献是什么？")  # 原问题完整保留

    def test_backbone_mapping(self):
        expanded, hits = expand_query("主干网络用了什么结构")
        assert "backbone" in expanded
        assert "主干网络" in hits

    def test_multiple_hits_accumulate(self):
        expanded, hits = expand_query("损失函数在数据集上的指标")
        for en in ("loss", "dataset", "metric"):
            assert en in expanded
        assert len(hits) >= 3

    def test_idempotent_english_query(self):
        """纯英文查询也可能含词典 key（如 transformer），不应破坏原查询。"""
        q = "how does the transformer encoder work"
        expanded, _ = expand_query(q)
        assert q in expanded

    def test_empty_query(self):
        assert expand_query("") == ("", [])

    def test_lexicon_entries_nonempty(self):
        for k, v in QUERY_LEXICON.items():
            assert k and v.strip(), f"词条为空：{k!r}"
