"""层级化分块（Hierarchical Chunking）。

不做固定字符硬切分：
  1. 先按「章节路径」把正文聚成父块；
  2. 父块内部再按句子边界切成子块（用于召回）；
  3. 子块记录父块 ID，检索命中子块后可向上扩展父块拿完整上下文；
  4. 图 / 表 / 公式各自独立成块，挂在所属章节的父块下；
  5. 子块的可索引文本前置标题与章节路径，让召回阶段也吃到结构上下文。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.entities import Chunk, Element, ElementType

FIGURE_NO_RE = re.compile(r"(?:figure|fig\.?|图)\s*(\d+[a-zA-Z]?)", re.I)
TABLE_NO_RE = re.compile(r"(?:table|tab\.?|表)\s*(\d+[a-zA-Z]?)", re.I)

# 正文里出现的图/表/公式引用锚点：用于"问某张图时联动正文分析句 + 原图 + caption"三件套召回。
# 普通论文 RAG 只召回 caption，会漏掉正文对这张图的分析句子（如 "As shown in Fig.3 ..."），回答不完整。
REF_ANCHOR_RE = re.compile(
    r"(?:figure|fig\.?|图)\s*(?P<fig_no>\d+[a-zA-Z]?)|"
    r"(?:table|tab\.?|表)\s*(?P<table_no>\d+[a-zA-Z]?)|"
    r"(?:eq\.?(?:uation)?|公式)\s*(?P<eq_no>\d+[a-zA-Z]?)|"
    # 章节锚点：Sec.4.2 / §4.2 / 第 4.2 节 / 第 3 章
    r"(?:section|sec\.?|§)\s*(?P<sec_en>\d+(?:\.\d+)*)|"
    r"第\s*(?P<sec_cn>\d+(?:\.\d+)*)\s*(?:节|章)|"
    # 附录锚点：Appendix A / App.B / 附录 C
    r"(?:appendix|app\.?|附录)\s*(?P<app_no>[A-Za-z]\b|\d+(?:\.\d+)*)",
    re.I,
)

MAX_CHILD_CHARS = 620
MAX_PARENT_CHARS = 2400
# 小节内相邻子块保留末句 overlap（按字符约 15%），防止 "As shown in Fig.3 ..." 这类句子被分块边界切断
CHILD_OVERLAP_CHARS = int(MAX_CHILD_CHARS * 0.15)
SENT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;])\s+")


@dataclass(frozen=True)
class ChunkParams:
    """分块参数。默认值**就是**当前生效值——改默认等于改所有人的索引，务必克制。

    参数化不是为了调着玩：切块预览要让「同一篇论文试不同参数」可比较（借鉴 ragvia），
    而预览必须跑**真实切块器**，不能另写一套近似实现——否则预览说好的参数入库后不一样。
    """

    child_chars: int = MAX_CHILD_CHARS
    child_overlap: int = CHILD_OVERLAP_CHARS
    parent_chars: int = MAX_PARENT_CHARS

    def __post_init__(self) -> None:
        """构造时就把参数夹到合法区间。

        刻意不等到 `build_chunks` 里再悄悄夹：切块预览会把 params 原样打印出来，
        如果夹紧发生在下游，预览显示的就是一组「没真正生效」的数字，
        等于让人照着假参数做决策。
        """
        child = max(60, int(self.child_chars))
        parent = max(child, int(self.parent_chars))
        # overlap 不能逼近块长：否则 flush 之后 buffer 只剩「一整个块长」的尾巴，
        # 下一轮立刻又超限、再 flush，原地打转。上限压到半个块长。
        overlap = max(0, min(int(self.child_overlap), child // 2))
        object.__setattr__(self, "child_chars", child)
        object.__setattr__(self, "parent_chars", parent)
        object.__setattr__(self, "child_overlap", overlap)

    def describe(self) -> str:
        return (
            f"child_chars={self.child_chars} / child_overlap={self.child_overlap}"
            f" / parent_chars={self.parent_chars}"
        )


DEFAULT_CHUNK_PARAMS = ChunkParams()

# 公式符号词典：把希腊字母/数学符号翻成可检索的英文与中文词。
# 没有它，纯符号公式块在中英文分词下都产生不了 token，等于检索不可达
# （评测实测：不带词典时「损失函数公式是什么」召回为 0）。
SYMBOL_NAMES = {
    "λ": "lambda 拉姆达",
    "φ": "phi 斐",
    "Ω": "Omega 欧米伽",
    "α": "alpha 阿尔法",
    "β": "beta 贝塔",
    "γ": "gamma 伽马",
    "θ": "theta 西塔",
    "ε": "epsilon 艾普西龙",
    "η": "eta 伊塔",
    "μ": "mu 缪",
    "σ": "sigma 西格玛",
    "Σ": "sigma 求和 sum",
    "π": "pi 圆周率",
    "Δ": "delta 德尔塔",
    "Γ": "Gamma 伽马",
    "ρ": "rho 柔",
    "τ": "tau 陶",
    "ω": "omega 欧米伽",
    "∂": "偏导 partial",
    "∇": "梯度 gradient nabla",
    "√": "平方根 sqrt",
    "∞": "无穷 infinity",
    "≈": "约等于 approximately",
    "≤": "小于等于 leq",
    "≥": "大于等于 geq",
    "∈": "属于 in",
    "²": "平方 squared",
    "³": "立方 cubed",
}
# 公式块的检索语境词：论文里最高频的公式类型是损失函数，带上这类词
# 让「损失函数」「目标函数」类查询能命中（元数据，非伪造内容）。
FORMULA_CONTEXT = "公式 formula 数学表达式 符号含义 损失函数 loss 目标函数 objective 变量 variable"


def _symbol_glossary(text: str) -> str:
    """抽取公式中出现的符号，翻成词典词（去重保序）。"""
    seen: set[str] = set()
    out: list[str] = []
    for ch in text or "":
        name = SYMBOL_NAMES.get(ch)
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return " ".join(out)


def _extract_anchors(text: str) -> list[str]:
    """抽取正文里的图/表/公式/章节/附录引用锚点，归一化为 fig3 / table2 / eq4 / sec4.2 / appA 形式。

    检索时若用户问"Figure 3"或"Sec.4.2"，这些锚点用来把引用句与被引用元素
    联动召回（普通论文 RAG 只召回 caption 或孤立段落，会漏掉正文分析句）。
    """
    out: list[str] = []
    for m in REF_ANCHOR_RE.finditer(text or ""):
        if m.group("fig_no"):
            out.append(f"fig{m.group('fig_no')}")
        elif m.group("table_no"):
            out.append(f"table{m.group('table_no')}")
        elif m.group("eq_no"):
            out.append(f"eq{m.group('eq_no')}")
        elif m.group("sec_en") or m.group("sec_cn"):
            no = m.group("sec_en") or m.group("sec_cn")
            out.append(f"sec{no}")
        elif m.group("app_no"):
            out.append(f"app{m.group('app_no').lower()}")
    seen: set[str] = set()
    res: list[str] = []
    for a in out:
        if a not in seen:
            seen.add(a)
            res.append(a)
    return res


def _tail_overlap(buffer: list[str], overlap_chars: int = CHILD_OVERLAP_CHARS) -> str:
    """取子块末句作为与下一块的 overlap 内容（约 15% 字符上限）。

    超长单句则取尾部若干字符，避免把"As shown in Fig.3 ..."这类跨块句子拦腰切断。
    """
    if not buffer or overlap_chars <= 0:
        return ""
    last = buffer[-1]
    if len(last) <= overlap_chars:
        return last
    return last[-overlap_chars:]


def _context_header(title: str, section_path: str) -> str:
    """生成索引上下文头。

    借鉴 Contextual Chunk Headers：把标题与章节路径前置进被索引文本，让 BM25
    和 Embedding 在召回阶段就能利用结构信息，而不只依赖 rerank 阶段补上下文。

    注意：这里刻意不写「论文」二字，避免任何含「论文」的查询把所有块错误抬升
    （与图表归属文本的污染防护保持一致）。
    """
    parts: list[str] = []
    if title and title.strip():
        parts.append(f"《{title.strip()[:80]}》")
    if section_path and section_path.strip():
        parts.append(f"章节 {section_path.strip()[:120]}")
    return " | ".join(parts)


def _with_index_header(text: str, *, title: str, section_path: str) -> str:
    """给可索引文本加章节头；无上下文时原样返回。"""
    header = _context_header(title, section_path)
    body = (text or "").strip()
    if not header:
        return body
    return f"{header}\n{body}" if body else header


def build_chunks(
    elements: list[Element],
    paper_id: str,
    title: str = "",
    params: ChunkParams | None = None,
) -> list[Chunk]:
    p = params or DEFAULT_CHUNK_PARAMS
    chunks: list[Chunk] = []
    seq = 0

    # 按章节路径分组，保持原文顺序
    groups: list[tuple[str, list[Element]]] = []
    for el in elements:
        key = el.section_path or ""
        if groups and groups[-1][0] == key:
            groups[-1][1].append(el)
        else:
            groups.append((key, [el]))

    for section_path, group in groups:
        # ---- 父块 ----
        seq += 1
        parent_id = f"{paper_id}-p{seq}"
        parent_text = _join([_indexable(el) for el in group])
        parent_body = parent_text[: p.parent_chars]
        parent = Chunk(
            chunk_id=parent_id,
            paper_id=paper_id,
            text=parent_body,
            role="parent",
            indexed=False,
            section_path=section_path,
            page=group[0].page,
            element_type=ElementType.text,
            token_estimate=estimate_tokens(parent_body),
        )
        chunks.append(parent)

        # ---- 子块：正文按句子切，图/表/公式各自成块 ----
        buffer: list[str] = []
        buffer_len = 0
        buffer_page = group[0].page
        buffer_el = ""

        def flush() -> None:
            nonlocal buffer, buffer_len, seq
            if not buffer:
                return
            body = " ".join(buffer).strip()
            if len(body) < 12:
                buffer, buffer_len = [], 0
                return
            # 索引侧上下文：标题 + 章节路径进入 text，BM25 与 Embedding 都能吃到
            text = _with_index_header(body, title=title, section_path=section_path)
            seq += 1
            chunks.append(
                Chunk(
                    chunk_id=f"{paper_id}-c{seq}",
                    paper_id=paper_id,
                    text=text,
                    element_id=buffer_el,
                    parent_chunk_id=parent_id,
                    role="child",
                    indexed=True,
                    page=buffer_page,
                    section_path=section_path,
                    element_type=ElementType.text,
                    ref_anchors=_extract_anchors(text),
                    token_estimate=estimate_tokens(text),
                )
            )
            # 与下一块的 overlap：把末句带入下一块开头，避免句子在分块边界被拦腰截断
            tail = _tail_overlap(buffer, p.child_overlap)
            buffer, buffer_len = ([tail] if tail else []), (len(tail) if tail else 0)

        for el in group:
            if el.element_type is not ElementType.text:
                flush()
                seq += 1
                figure_no = ""
                table_no = ""
                if el.element_type is ElementType.figure:
                    m = FIGURE_NO_RE.search(el.caption or el.text or "")
                    figure_no = m.group(1) if m else ""
                elif el.element_type is ElementType.table:
                    m = TABLE_NO_RE.search(el.caption or el.text or "")
                    table_no = m.group(1) if m else ""
                indexed_text = _with_index_header(
                    _indexable(el, title=title), title=title, section_path=section_path
                )
                chunks.append(
                    Chunk(
                        chunk_id=f"{paper_id}-c{seq}",
                        paper_id=paper_id,
                        text=indexed_text,
                        element_id=el.element_id,
                        parent_chunk_id=parent_id,
                        role="child",
                        indexed=True,
                        page=el.page,
                        section_path=section_path,
                        element_type=el.element_type,
                        image_url=el.image_url,
                        figure_no=figure_no,
                        table_no=table_no,
                        ref_anchors=[],
                        token_estimate=estimate_tokens(indexed_text),
                    )
                )
                continue

            for sent in _split_sentences(el.text, p.child_chars):
                sent = sent.strip()
                if not sent:
                    continue
                buffer.append(sent)
                buffer_page = el.page
                buffer_el = el.element_id
                buffer_len += len(sent)
                if buffer_len >= p.child_chars:
                    flush()
        flush()

    return chunks


def _indexable(el: Element, title: str = "") -> str:
    """生成用于检索/嵌入的文本表示。

    注意：归属后缀里刻意不放「论文」这类高频查询词——否则任何带「论文」的
    提问都会把所有图表块的排名往上抬，挤掉真正的答案（评测实测的污染点）。
    """
    if el.element_type is ElementType.figure:
        cap = (el.caption or el.text or "").strip()
        tail = f"（出自《{title}》第 {el.page} 页）" if title else f"（第 {el.page} 页）"
        return f"[Figure] {cap}{tail}" if cap else f"[Figure] 第 {el.page} 页的插图{tail}"
    if el.element_type is ElementType.table:
        cap = (el.caption or "").strip()
        body = (el.text or "").strip()
        return f"[Table] {cap}\n{body}".strip() if cap else f"[Table] {body}"
    if el.element_type is ElementType.formula:
        body = (el.latex or el.text or "").strip()
        glossary = _symbol_glossary(body)
        parts = [f"[Formula] {body}"]
        if glossary:
            parts.append(f"符号释义：{glossary}")
        parts.append(FORMULA_CONTEXT)
        return "\n".join(parts)
    return el.text


def _join(parts: list[str]) -> str:
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not p or p in seen:
            continue
        seen.add(p)
        out.append(p)
    return "\n".join(out)


def _split_sentences(text: str, max_chars: int = MAX_CHILD_CHARS) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    pieces = SENT_SPLIT_RE.split(text)
    merged: list[str] = []
    cur = ""
    for piece in pieces:
        if len(cur) + len(piece) <= max_chars:
            cur = f"{cur} {piece}".strip()
        else:
            if cur:
                merged.append(cur)
            # 超长单句再按长度硬切（兜底，避免超长块）
            while len(piece) > max_chars:
                merged.append(piece[:max_chars])
                piece = piece[max_chars:]
            cur = piece
    if cur:
        merged.append(cur)
    return merged


def estimate_tokens(text: str) -> int:
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return int(cjk / 1.5 + other / 4) + 1


__all__ = [
    "build_chunks",
    "estimate_tokens",
    "ChunkParams",
    "DEFAULT_CHUNK_PARAMS",
    "MAX_CHILD_CHARS",
    "CHILD_OVERLAP_CHARS",
    "MAX_PARENT_CHARS",
]
