"""① PDF 解析模块入口（MinerU 优先，未安装时自动回退 PyMuPDF）。

真正实现在 `app/adapters/pdf_parser.py`，这里只做「调用 + 结构化输出」，
不复制解析逻辑——避免两套实现日后漂移。

用法（在 backend/ 目录执行）：
    python pdf_parser.py ../data/samples/msva.pdf              # 打印解析摘要
    python pdf_parser.py ../data/samples/msva.pdf --stats      # 统计各类元素数量
    python pdf_parser.py ../data/samples/msva.pdf --json out.json   # 导出完整结构化 JSON
    python pdf_parser.py ../data/samples/msva.pdf --only figures    # 只看图 / 表 / 公式

输出结构：正文段落 / Figure（PNG 单独存到 data/static/assets/）/ Table（HTML）/
公式（LaTeX）/ 页码 / bbox 坐标 / 元数据（标题·作者·年份·会议）· 章节大纲。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from runtime import bootstrap, die


def parse(pdf_path: str | Path) -> tuple:
    """解析 PDF，返回 (ParsedDocument, 解析器)。"""
    settings, container = bootstrap()
    from app.adapters.pdf_parser import build_pdf_parser

    pdf = Path(pdf_path).expanduser().resolve()
    if not pdf.exists():
        die(f"文件不存在：{pdf}")

    parser = build_pdf_parser(settings, lambda pid: settings.asset_dir / pid)
    work_dir = settings.parse_dir / pdf.stem
    work_dir.mkdir(parents=True, exist_ok=True)

    # 论文 id 只用于给图片归类目录，和入库阶段的正式 paper_id 无关
    doc = parser.parse(pdf, work_dir, pdf.stem)
    return doc, parser


def to_dict(doc) -> dict:
    """把 ParsedDocument 转成可序列化的结构化 JSON。"""
    return {
        "title": doc.title,
        "authors": doc.authors,
        "year": doc.year,
        "venue": doc.venue,
        "abstract": doc.abstract,
        "page_count": doc.page_count,
        "engine": doc.engine,
        "outline": [
            {"level": s.level, "title": s.title, "page": getattr(s, "page", 0)}
            for s in doc.outline
        ],
        "elements": [
            {
                "element_id": e.element_id,
                "element_type": e.element_type.value,
                "page": e.page,
                "order": e.order,
                "section_path": e.section_path,
                "bbox": list(e.bbox),
                "caption": e.caption,
                "image_url": e.image_url,
                "has_html": bool(e.html),
                "has_latex": bool(e.latex),
                "text": e.text,
                "html": e.html,
                "latex": e.latex,
            }
            for e in doc.elements
        ],
    }


def print_summary(doc, parser) -> None:
    counts: dict[str, int] = {}
    for e in doc.elements:
        counts[e.element_type.value] = counts.get(e.element_type.value, 0) + 1

    print(f"解析引擎      : {parser.engine}")
    print(f"标题          : {doc.title or '(未识别)'}")
    print(f"作者 / 年份   : {doc.authors or '-'} / {doc.year or '-'}  |  {doc.venue or '-'}")
    print(f"页数          : {doc.page_count}")
    print(f"章节大纲      : {len(doc.outline)} 节")
    print(f"元素总数      : {len(doc.elements)}")
    for k in sorted(counts):
        print(f"  - {k:<10}{counts[k]}")
    print()

    # 图 / 表 / 公式各挑一条示例，证明「图是对外可访问的静态文件」
    wanted = ("figure", "table", "formula")
    for t in wanted:
        sample = next((e for e in doc.elements if e.element_type.value == t), None)
        if sample is None:
            continue
        print(f"[{t}] 第 {sample.page} 页 · {sample.section_path or '(无章节)'}")
        if sample.image_url:
            print(f"     图像：{sample.image_url}")
        if sample.latex:
            print(f"     LaTeX：{sample.latex[:80]}")
        if sample.html:
            print(f"     HTML ：{sample.html[:80]}")
        if sample.caption:
            print(f"     图注：{sample.caption[:80]}")
        if sample.bbox:
            print(f"     bbox ：{[round(x, 1) for x in sample.bbox]}")
        print()


def print_filtered(doc, only: str) -> None:
    for e in doc.elements:
        if e.element_type.value != only:
            continue
        head = f"p{e.page:<3}{e.element_type.value:<8}"
        body = (e.latex or e.caption or e.html.replace("\n", " ")[:60] or e.text)[:90]
        extra = f"  img={e.image_url}" if e.image_url else ""
        print(f"{head}{body}{extra}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PDF 论文版面解析（MinerU / PyMuPDF）")
    ap.add_argument("pdf", help="PDF 文件路径")
    ap.add_argument("--json", dest="json_out", default="", help="导出完整结构化 JSON 到该路径")
    ap.add_argument("--only", default="", choices=["text", "figure", "table", "formula"],
                    help="只列出某一类元素")
    ap.add_argument("--stats", action="store_true", help="只打印统计摘要")
    args = ap.parse_args(argv)

    doc, parser = parse(args.pdf)

    if args.json_out:
        out = Path(args.json_out)
        out.write_text(json.dumps(to_dict(doc), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"✓ 已导出 {len(doc.elements)} 个元素 → {out}")
        return 0
    if args.only:
        print_filtered(doc, args.only)
        return 0
    if args.stats:
        print_summary(doc, parser)
        return 0
    print_summary(doc, parser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
