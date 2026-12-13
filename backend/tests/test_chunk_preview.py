"""切块预览与 A/B 对比测试。

重点不在「跑通」，而在三条口径：
1. 单元粒度**不随** --chunk-size 变——否则 A/B 的覆盖率分母不同，Δ 没有意义；
2. 覆盖率的反面（长句被硬切断）要能被判出来，而不是恒报 100%；
3. 重叠浪费不把「章节索引头」算成重复——那个头每块都有，算进去会把真浪费淹掉。
"""
from app.domain.entities import Element, ElementType
from app.pipelines.chunk_preview import (
    _boundary_overlap,
    _chunk_body,
    _percentile,
    _units_of_text,
    compare_previews,
    format_compare,
    format_preview,
    original_units,
    preview,
)
from app.pipelines.chunking import ChunkParams, DEFAULT_CHUNK_PARAMS, build_chunks


def _el(eid: str, etype: ElementType, text: str, page: int = 1, **kw) -> Element:
    return Element(element_id=eid, paper_id="p1", element_type=etype, text=text, page=page, **kw)


SENT = "Dense prediction needs fine detail and a wide receptive field for accuracy."  # 75 字


def _sentence(i: int) -> str:
    """每句都要不同：句子重复会让块文本本身就重复，重叠浪费的断言就没意义了。"""
    return f"S{i:02d} observes that dense prediction needs both fine detail and a wide receptive field."


def _paragraph(n: int = 10, section: str = "2. Method") -> list[Element]:
    body = " ".join(_sentence(i) for i in range(n))
    return [_el("x1", ElementType.text, body, section_path=section)]


# --------------------------------------------------------------- 参数钳制
def test_chunk_params_clamped_at_construction():
    """参数在构造时夹紧：预览打印的必须就是真正生效的。"""
    p = ChunkParams(child_chars=30, child_overlap=999, parent_chars=10)
    assert p.child_chars == 60  # 下限 60
    assert p.child_overlap == 30  # 上限 = 半个块长 = 60 // 2
    assert p.parent_chars == 60  # 父块不能短于子块


def test_default_chunk_params_equal_legacy_defaults():
    """默认值必须与「不传 params」等价，否则接上参数化那天就等于悄悄改了索引。"""
    els = _paragraph(12)
    assert build_chunks(els, "p1", "T") == build_chunks(els, "p1", "T", DEFAULT_CHUNK_PARAMS)


# --------------------------------------------------------------- 单元口径
def test_units_are_sentences_not_merged_groups():
    """10 句拼成一段 -> 必须拆出 10 个单元（分块器会合并到 620 字，那是块的粒度）。"""
    units = original_units(_paragraph(10))
    assert len(units) == 10
    assert [u["text"] for u in units] == [_sentence(i) for i in range(10)]


def test_units_split_cjk_sentences_without_space():
    """中文句号后面通常不带空格，切分必须认这条，否则整段只算一个单元。"""
    text = "第一句足够长的中文句子内容。第二句也足够长的中文内容说明。"
    pieces = _units_of_text(text)
    assert pieces == ["第一句足够长的中文句子内容。", "第二句也足够长的中文内容说明。"]


def test_units_skip_fragments_shorter_than_chunk_drop_threshold():
    """短于 12 字的碎片根本不会进块，算进分母会让覆盖率永远上不去。"""
    els = [_el("x1", ElementType.text, "Short. Also short. " + SENT)]
    units = original_units(els)
    assert [u["text"] for u in units] == [SENT]


def test_unit_count_independent_of_chunk_size():
    """A/B 可比的前提：换 --chunk-size 不改变原文单元总数。"""
    els = _paragraph(10) + [_el("f1", ElementType.figure, "", caption="Figure 3: pipeline overview")]
    a = preview(els, "p1", "T", ChunkParams(child_chars=620))
    b = preview(els, "p1", "T", ChunkParams(child_chars=300))
    assert a["stats"]["units"] == b["stats"]["units"] == 11


# --------------------------------------------------------------- 覆盖率
def test_coverage_full_when_every_sentence_fits():
    result = preview(_paragraph(10), "p1", "T", ChunkParams(child_chars=620))
    assert result["stats"]["coverage_ratio"] == 1.0
    assert result["stats"]["covered_units"] == result["stats"]["units"]
    assert result["stats"]["gap_count"] == 0


def test_long_sentence_cut_by_chunk_size_shows_as_gap():
    """900 字无标点的长句 + 300 字块长：整句塞不进任何块，必须报成空洞而不是 100%。"""
    blob = "a" * 900
    els = [_el("x1", ElementType.text, blob)]
    result = preview(els, "p1", "T", ChunkParams(child_chars=300))
    assert result["stats"]["units"] == 1
    assert result["stats"]["covered_units"] == 0
    assert result["stats"]["coverage_ratio"] == 0.0
    assert result["stats"]["gap_count"] == 1
    assert result["stats"]["largest_gap"] == 1


def test_figure_unit_covered_through_indexable_text():
    """图的 caption 进了 [Figure] 块文本，就该算覆盖——否则图表多的论文永远显示切漏。"""
    els = [
        _el("x1", ElementType.text, SENT),
        _el("f1", ElementType.figure, "", caption="Figure 3: pipeline overview", page=2),
    ]
    result = preview(els, "p1", "T")
    assert result["stats"]["units"] == 2
    assert result["stats"]["covered_units"] == 2


# --------------------------------------------------------------- 重叠浪费
def test_overlap_waste_zero_when_overlap_disabled():
    """overlap=0 时即使每块都带着同一个章节头，也必须报 0 重复（索引头不算浪费）。"""
    result = preview(_paragraph(10), "p1", "Paper Title", ChunkParams(child_chars=200, child_overlap=0))
    assert result["stats"]["children"] > 1
    assert result["stats"]["overlap_waste_ratio"] == 0.0
    assert result["stats"]["overlap_pairs"] == 0
    assert result["stats"]["dup_chars"] == 0


def test_overlap_waste_detected_when_overlap_on():
    result = preview(_paragraph(10), "p1", "Paper Title", ChunkParams(child_chars=200, child_overlap=40))
    # 40 字尾句被带入下一块 -> 块间接头必须被量出来，浪费比例 > 0
    assert result["stats"]["overlap_pairs"] >= 1
    assert result["stats"]["dup_chars"] >= 40
    assert result["stats"]["overlap_waste_ratio"] > 0


def test_boundary_overlap_counts_truncated_tail():
    """末句超长时带过去的是半句，也必须量得到——按「整句重复」统计会恒报 0。"""
    assert _boundary_overlap("head SENTENCE", "SENTENCE tail") == 8
    assert _boundary_overlap("abc", "xyz") == 0
    assert _boundary_overlap("", "abc") == 0


def test_section_header_stripped_from_body():
    """_chunk_body 只剥块首的索引头，正文一个字都不能动。"""
    els = _paragraph(2, section="3. Results")
    chunk = [c for c in build_chunks(els, "p1", "Paper Title") if c.role == "child"][0]
    body = _chunk_body(chunk.text, "Paper Title", chunk.section_path)
    assert body.startswith("S00 observes")
    assert body.endswith("receptive field.")
    assert "Paper Title" not in body
    assert "章节 3. Results" not in body


# --------------------------------------------------------------- 分位数与对比
def test_percentile_nearest_rank_is_hand_checkable():
    values = [10, 20, 30, 40]
    assert _percentile(values, 0.10) == 10  # 秩 ceil(0.4)=1 -> 下标 0
    assert _percentile(values, 0.50) == 20  # 秩 ceil(2.0)=2 -> 下标 1（中位数，不能是 30）
    assert _percentile(values, 0.90) == 40  # 秩 ceil(3.6)=4 -> 下标 3


def test_percentile_single_and_empty():
    assert _percentile([7], 0.9) == 7
    assert _percentile([], 0.5) == 0


def test_compare_same_params_is_identity():
    els = _paragraph(10)
    a = preview(els, "p1", "T")
    b = preview(els, "p1", "T")
    diff = compare_previews(a, b)
    assert diff["content"]["jaccard"] == 1.0
    assert diff["content"]["only_a"] == 0 and diff["content"]["only_b"] == 0
    assert all(item["delta"] == 0 for item in diff["deltas"].values())


def test_compare_reports_smaller_chunks_as_more_blocks():
    els = _paragraph(10)
    a = preview(els, "p1", "T", ChunkParams(child_chars=620))
    b = preview(els, "p1", "T", ChunkParams(child_chars=200))
    diff = compare_previews(a, b)
    assert diff["deltas"]["children"]["delta"] > 0  # 块更小 -> 块更多
    assert diff["deltas"]["chars_avg"]["delta"] < 0  # 均长下降
    assert diff["deltas"]["units"]["delta"] == 0  # 分母不动，Δ 才有意义
    assert 0.0 <= diff["content"]["jaccard"] < 1.0


def test_compare_uses_multiset_not_set():
    """重复块是真实缺陷，用集合会把「A 有 2 个同文块」压成 1 个，看不见。"""
    same = preview(_paragraph(10), "p1", "T")
    # 同一段原文接两遍：块文本多重集里必然出现重复项
    doubled = preview(_paragraph(10) + _paragraph(10), "p1", "T")
    diff = compare_previews(same, doubled)
    assert diff["content"]["only_b"] > 0


# --------------------------------------------------------------- 输出
def test_format_preview_and_compare_lines():
    result = preview(_paragraph(10), "p1", "T", ChunkParams(child_chars=200, child_overlap=40))
    lines = format_preview(result)
    assert any("覆盖率" in line for line in lines)
    assert any("重叠浪费" in line for line in lines)
    diff = compare_previews(result, preview(_paragraph(10), "p1", "T"))
    text = "\n".join(format_compare(diff))
    assert "A/B 对比" in text
    assert "Jaccard" in text


def test_sample_list_truncated_to_limit():
    result = preview(_paragraph(20), "p1", "T", ChunkParams(child_chars=200))
    assert len(result["samples"]) == 5
    assert all(len(s["text"]) <= 140 for s in result["samples"])
    assert result["chunk_texts"] and len(result["chunk_texts"]) == result["stats"]["children"]
