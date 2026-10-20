"""分块与符号词典测试。"""
from app.domain.entities import Element, ElementType
from app.pipelines.chunking import build_chunks, estimate_tokens, _symbol_glossary


def _el(eid: str, etype: ElementType, text: str, page: int = 1, **kw) -> Element:
    return Element(element_id=eid, paper_id="p1", element_type=etype, text=text, page=page, **kw)


def test_text_chunks_keep_parent_link():
    els = [
        _el("x1", ElementType.text, "Dense prediction tasks require detail. " * 8),
        _el("x2", ElementType.text, "Prior work finetunes the whole backbone. " * 8),
    ]
    chunks = build_chunks(els, "p1", "T")
    parents = [c for c in chunks if c.role == "parent"]
    children = [c for c in chunks if c.role == "child"]
    assert len(parents) == 1  # 同章节聚成一个父块
    assert children, "应产生子块"
    assert all(c.parent_chunk_id == parents[0].chunk_id for c in children)
    assert all(c.indexed for c in children)
    assert not parents[0].indexed  # 父块不直接入索引


def test_multimodal_elements_become_own_chunks():
    els = [
        _el("x1", ElementType.text, "Method description. " * 10),
        _el("g1", ElementType.figure, "Figure 1: mIoU comparison on ADE20K.", page=3),
        _el("t1", ElementType.table, "Table 1: Main results. Method | mIoU\nA | 45.2", page=3),
        _el("f1", ElementType.formula, "L = Σ λ_i", page=2, latex="L = \\sum_i \\lambda_i"),
    ]
    chunks = build_chunks(els, "p1", "T")
    by_type = {}
    for c in chunks:
        by_type.setdefault(c.element_type, []).append(c)
    assert len(by_type[ElementType.figure]) == 1
    assert len(by_type[ElementType.table]) == 1
    assert len(by_type[ElementType.formula]) == 1
    # 图/表编号从文本中抽取
    assert by_type[ElementType.figure][0].figure_no == "1"
    assert by_type[ElementType.table][0].table_no == "1"
    # 图表块挂在所属章节父块下
    for c in by_type[ElementType.figure] + by_type[ElementType.table] + by_type[ElementType.formula]:
        assert c.parent_chunk_id


def test_formula_chunk_has_symbol_glossary():
    """公式符号词典：纯符号公式必须产生可检索 token（评测 M1/M5 的修复点）。"""
    els = [_el("f1", ElementType.formula, "L = Σ_i λ_i ||f(x)-φ(x)|| + α Ω(z)", page=2)]
    chunks = build_chunks(els, "p1", "T")
    formula = [c for c in chunks if c.element_type is ElementType.formula][0]
    text = formula.text
    for kw in ("lambda", "phi", "Omega", "alpha", "公式", "损失函数"):
        assert kw in text, f"公式块缺少检索词 {kw}"


def test_symbol_glossary_dedup():
    g = _symbol_glossary("λ + λ + Ω")
    assert g.count("lambda") == 1
    assert "Omega" in g


def test_figure_attribution_avoids_pollution():
    """归属文本不能含「论文」——否则任何带「论文」的查询都会错误 boost 图表块。"""
    els = [_el("g1", ElementType.figure, "Figure 1: results.", page=3)]
    chunks = build_chunks(els, "p1", "My Paper Title")
    fig = [c for c in chunks if c.element_type is ElementType.figure][0]
    assert "论文" not in fig.text
    assert "My Paper Title" in fig.text  # 标题仍保留，支持按论文名检索
    assert "第 3 页" in fig.text


def test_estimate_tokens_cjk_heavier():
    zh = estimate_tokens("中文" * 10)
    en = estimate_tokens("a" * 20)
    assert zh > en  # 中日韩字符按 1.5 字符/token 折算，比英文重
