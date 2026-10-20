"""BM25 与 RRF / 多篇均衡测试。"""
from app.repositories.bm25_repo import BM25Index, tokenize
from app.domain.entities import Chunk, ElementType
from app.services.retrieval import _rrf, _diversify_by_paper


class TestBM25:
    def test_tokenize_mixed(self):
        toks = tokenize("The adapter uses cross-attention 注意力机制")
        assert "adapter" in toks
        assert "cross-attention" in toks or "cross" in toks
        assert any("\u4e00" <= t[0] <= "\u9fff" for t in toks)  # 中文 unigram
        assert "the" not in toks  # 停用词

    def test_chinese_bigram(self):
        toks = tokenize("主干网络")
        assert "主干" in toks and "网络" in toks

    def test_ranking_prefers_relevant(self):
        idx = BM25Index()
        idx.rebuild([
            ("c1", "the cat sat on the mat", "p1"),
            ("c2", "deep learning segmentation adapter transformer", "p1"),
            ("c3", "cat food and mat", "p1"),
        ])
        hits = idx.search("adapter transformer", 3, None)
        assert hits[0][0] == "c2"

    def test_paper_filter(self):
        idx = BM25Index()
        idx.rebuild([
            ("c1", "adapter method", "p1"),
            ("c2", "adapter method", "p2"),
        ])
        assert [cid for cid, _ in idx.search("adapter", 5, ["p2"])] == ["c2"]
        assert len(idx.search("adapter", 5, None)) == 2

    def test_empty_index(self):
        assert BM25Index().search("anything", 5, None) == []


class TestRRF:
    def test_fusion_combines_both_paths(self):
        dense = [("a", 0.9), ("b", 0.8)]
        sparse = [("b", 5.0), ("c", 4.0)]
        fused = _rrf(dense, sparse, k=60)
        ids = [cid for cid, _ in fused]
        assert set(ids) == {"a", "b", "c"}
        assert fused[0][0] == "b"  # 两路都命中的排最前
        # 分数随排名衰减
        scores = dict(fused)
        assert scores["b"] > scores["a"] > 0

    def test_rrf_k_larger_flattens(self):
        dense = [("a", 0.9), ("b", 0.8)]
        fused_small = dict(_rrf(dense, [], k=1))
        fused_large = dict(_rrf(dense, [], k=1000))
        assert fused_small["a"] - fused_small["b"] > fused_large["a"] - fused_large["b"]


def _chunk(cid: str, paper: str) -> Chunk:
    return Chunk(chunk_id=cid, paper_id=paper, text="t", element_type=ElementType.text)


class TestDiversify:
    def test_single_paper_unchanged(self):
        fused = [("a", 3.0), ("b", 2.0), ("c", 1.0)]
        cmap = {"a": _chunk("a", "p1"), "b": _chunk("b", "p1"), "c": _chunk("c", "p1")}
        assert _diversify_by_paper(fused, cmap) == fused

    def test_round_robin_interleaves(self):
        fused = [("a1", 9.0), ("a2", 8.0), ("a3", 7.0), ("b1", 6.0), ("b2", 5.0)]
        cmap = {cid: _chunk(cid, "p1" if cid.startswith("a") else "p2") for cid, _ in fused}
        out = _diversify_by_paper(fused, cmap)
        papers = [cmap[cid].paper_id for cid, _ in out]
        assert papers[0] != papers[1]  # 相邻来自不同论文
        assert papers.count("p1") == 3 and papers.count("p2") == 2  # 不丢条目

    def test_missing_chunks_skipped(self):
        fused = [("a1", 9.0), ("ghost", 8.0), ("b1", 6.0)]
        cmap = {"a1": _chunk("a1", "p1"), "b1": _chunk("b1", "p2")}
        out = _diversify_by_paper(fused, cmap)
        assert [cid for cid, _ in out] == ["a1", "b1"]
