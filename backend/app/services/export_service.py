"""导出服务：BibTeX 文献条目 + 无依赖 .docx 生成。

BibTeX 直接从论文元数据生成（⭐ 亮点功能）：阅读者精读后一键导出可被
Zotero / BibTeX 管理的引用条目。docx 用标准库 zipfile 直接拼 OOXML，
不引入 python-docx 等重型依赖，保证环境零额外安装即可导出。
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape

from app.domain.entities import Paper

_BIB_TYPE_WITH_VENUE = "inproceedings"   # 有 venue 视为会议论文
_BIB_TYPE_PLAIN = "article"              # 无 venue 视为预印本/期刊文章


def _slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "", text).lower()


def _citekey(paper: Paper) -> str:
    """生成稳定且可读的引用键：首作者姓 + 年份 + 标题关键词。"""
    year = paper.year or "nd"
    first_author = ""
    if paper.authors:
        # 取第一个作者片段，优先按逗号/分号/换行拆分，再去掉邮箱与机构噪声
        seg = re.split(r"[;,\n]", paper.authors.strip())[0].strip()
        seg = re.sub(r"@.*", "", seg).strip()          # 去邮箱
        seg = re.sub(r"\b(university|institute|lab|labs|inc|corp)\b.*", "", seg, flags=re.I)
        first_author = _slug(seg.split()[-1]) if seg.split() else ""
    if not first_author:
        # 没有作者就取标题首词
        first_author = _slug((paper.title or "paper").split()[0]) or "paper"
    title_word = _slug((paper.title or "paper").split()[-1]) or "paper"
    return f"{first_author}{year}{title_word}"[:48]


def _bibtex_fields(paper: Paper) -> dict[str, str]:
    fields: dict[str, str] = {"title": paper.title}
    if paper.authors:
        fields["author"] = _clean_authors(paper.authors)
    if paper.year:
        fields["year"] = paper.year
    if paper.venue:
        fields["booktitle" if _BIB_TYPE_WITH_VENUE == "inproceedings" else "journal"] = paper.venue
    if paper.abstract:
        fields["abstract"] = paper.abstract[:800]
    # 溯源：把本系统的 paper_id 写进 note，便于核对是哪篇
    fields["note"] = f"Literag paper_id: {paper.paper_id}"
    return fields


def _clean_authors(raw: str) -> str:
    """尽量规整成 'Last, First and Last2, First2'。原始串缺失时原样保留。"""
    # 先按常见分隔符拆成候选作者
    parts = re.split(r"[;,\n]| and ", raw)
    cleaned = []
    for p in parts:
        p = p.strip()
        if not p or "@" in p and len(p) < 4:
            continue
        p = re.sub(r"@\S+", "", p).strip()       # 去邮箱
        p = re.sub(r"\s+", " ", p)
        if p:
            cleaned.append(p)
    if not cleaned:
        return raw.strip()
    # 简单 "名 姓" -> "姓, 名"
    out = []
    for name in cleaned:
        toks = name.split()
        if len(toks) >= 2:
            out.append(f"{toks[-1]}, {' '.join(toks[:-1])}")
        else:
            out.append(name)
    return " and ".join(out)


def paper_to_bibtex(paper: Paper) -> str:
    entry_type = _BIB_TYPE_WITH_VENUE if paper.venue else _BIB_TYPE_PLAIN
    key = _citekey(paper)
    lines = [f"@{entry_type}{{{key},"]
    for k, v in _bibtex_fields(paper).items():
        lines.append(f"  {k} = {{{v}}},")
    body = "\n".join(lines)
    body = body.rstrip(",") + "\n}\n"   # 去掉最后一个逗号
    return body


def build_bibtex(papers: list[Paper]) -> str:
    if not papers:
        return ""
    seen: dict[str, int] = {}
    blocks: list[str] = []
    for p in papers:
        block = paper_to_bibtex(p)
        # 引用键去重：冲突时追加序号
        m = re.search(r"@\w+\{([^,]+),", block)
        if m:
            base = m.group(1)
            n = seen.get(base, 0) + 1
            seen[base] = n
            if n > 1:
                block = block.replace(f"{{{base},", f"{{{base}{n},", 1)
        blocks.append(block)
    return "\n".join(blocks)


# ------------------------------------------------------------------ .docx 生成
DOCX_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
DOCX_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    "</Relationships>"
)


def _docx_escape(text: str) -> str:
    return escape(text).replace("\n", "<w:br/>")


def _para(text: str, *, bold: bool = False, size: int = 22) -> str:
    rpr = f'<w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr>' if bold else f'<w:rPr><w:sz w:val="{size}"/></w:rPr>'
    return (
        f'<w:p><w:r>{rpr}<w:t xml:space="preserve">{_docx_escape(text)}</w:t></w:r></w:p>'
    )


@dataclass
class DocxMessage:
    role: str
    content: str


def messages_to_docx(title: str, messages: list[DocxMessage]) -> bytes:
    """把多轮对话拼成最小可用的 .docx（OOXML），无需任何第三方库。"""
    body_parts: list[str] = [_para(title, bold=True, size=32)]
    for m in messages:
        role_label = "问题" if m.role == "user" else "回答"
        body_parts.append(_para(f"【{role_label}】", bold=True, size=22))
        # 按换行拆段，避免超长单行
        for line in (m.content or "").split("\n"):
            body_parts.append(_para(line, size=22))
        body_parts.append(_para("", size=22))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body_parts)}</w:body></w:document>'
    )
    buf = __import__("io").BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", DOCX_CONTENT_TYPES)
        z.writestr("_rels/.rels", DOCX_RELS)
        z.writestr("word/document.xml", document)
    return buf.getvalue()
