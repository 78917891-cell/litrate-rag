"""生成用于自测的合成论文 PDF（含标题/摘要/章节/表格/插图）。

用途：在没有真实顶会 PDF 时，也能把「上传 → 解析 → 入库 → 图表问答」跑一遍。

    python scripts/make_sample_pdf.py
    python scripts/make_sample_pdf.py data/samples/msva.pdf --title "My Paper"
"""

from __future__ import annotations

import argparse
from pathlib import Path


ARIAL = r"C:\Windows\Fonts\arial.ttf"
ARIAL_BD = r"C:\Windows\Fonts\arialbd.ttf"


def build(doc, title: str, authors: str) -> None:
    import os

    import fitz  # pymupdf（新版本建议 import pymupdf，此处保持兼容）

    W, H = fitz.paper_rect("a4").width, fitz.paper_rect("a4").height
    # Helvetica 只有 WinAnsi 编码，写不出希腊字母；公式行必须用带希腊字形的字体
    REG = ARIAL if os.path.exists(ARIAL) else ""
    BOLD = ARIAL_BD if os.path.exists(ARIAL_BD) else ""

    def new_page():
        return doc.new_page(width=W, height=H)

    def put(page, y, text, size=10.5, bold=False, x=60):
        fontfile = (BOLD or REG) if bold else REG
        if fontfile:
            page.insert_text(
                (x, y), text, fontfile=fontfile, fontname="F0", fontsize=size, color=(0.1, 0.1, 0.15)
            )
        else:
            page.insert_text((x, y), text, fontname="helv", fontsize=size, color=(0.1, 0.1, 0.15))
        return y + size * 1.9

    # ---------------- 第 1 页：标题、摘要、引言 ----------------
    p = new_page()
    y = 90
    y = put(p, y, title, size=17, bold=True)
    y = put(p, y, authors, size=10.5)
    y += 18
    y = put(p, y, "Abstract", size=13, bold=True)
    abstract = (
        "We present a multi-scale vision adapter (MSVA) that augments frozen backbones "
        "with lightweight scale-aware tokens for dense prediction. MSVA inserts parallel "
        "adapters after each stage, aggregating features across scales with a shared "
        "cross-attention bottleneck. On ADE20K semantic segmentation, MSVA improves mIoU "
        "from 45.2 to 48.7 with only 2.1M extra parameters, and on COCO instance "
        "segmentation it raises mask AP from 41.3 to 43.6 without finetuning the backbone."
    )
    for line in _wrap(abstract, 88):
        y = put(p, y, line)
    y += 20

    y = put(p, y, "1. Introduction", size=13, bold=True)
    for line in _wrap(
        "Dense prediction tasks require both high-resolution detail and large receptive "
        "fields. Prior work either finetunes the entire backbone, which is costly, or "
        "attaches heavy decoders that ignore intermediate scales. We ask whether a "
        "frozen backbone can be adapted efficiently by injecting scale-aware tokens.",
        88,
    ):
        y = put(p, y, line)
    y += 12
    for line in _wrap(
        "Our contributions are threefold. (1) A scale-aware adapter inserted into every "
        "stage of a frozen backbone. (2) A cross-attention bottleneck that exchanges "
        "information between scales. (3) State-of-the-art trade-off between accuracy and "
        "trainable parameters on ADE20K and COCO.",
        88,
    ):
        y = put(p, y, line)

    # ---------------- 第 2 页：方法 + 公式 ----------------
    p = new_page()
    y = 80
    y = put(p, y, "2. Method", size=13, bold=True)
    y = put(p, y, "2.1 Scale-aware adapter", size=11.5, bold=True)
    for line in _wrap(
        "Given the feature map of stage i, the adapter projects it into a low-dimensional "
        "bottleneck, applies depth-wise convolution, and re-projects it back. The output "
        "is added to the original feature with a learnable scale factor.",
        88,
    ):
        y = put(p, y, line)
    y += 16
    # 希腊字母用 Arial 才写得进 PDF（Helvetica 只有 WinAnsi 编码）
    y = put(p, y, "L = \u03a3_i \u03bb_i || f(x) - \u03c6(x) ||^2_2 + \u03b1 \u03a9(z)", size=13)
    y += 6
    for line in _wrap(
        "where \u03bb_i weights each stage, \u03c6 denotes the frozen backbone, and \u03a9 is a "
        "sparsity regularizer on the bottleneck activations z.",
        88,
    ):
        y = put(p, y, line)
    y += 14
    y = put(p, y, "2.2 Cross-attention bottleneck", size=11.5, bold=True)
    for line in _wrap(
        "Tokens from all stages are pooled and fed into a shared cross-attention module "
        "with 4 heads and hidden size 256. The aggregated tokens are broadcast back to "
        "each stage, enabling early layers to access semantic context.",
        88,
    ):
        y = put(p, y, line)

    # ---------------- 第 3 页：实验表格 + 插图 ----------------
    p = new_page()
    y = 80
    y = put(p, y, "3. Experiments", size=13, bold=True)
    y = put(p, y, "3.1 Main results", size=11.5, bold=True)

    rows = [
        ["Method", "Backbone", "Params(M)", "mIoU", "AP(mask)"],
        ["Baseline", "Swin-B", "88.0", "45.2", "41.3"],
        ["+ Decoder", "Swin-B", "112.4", "46.9", "42.5"],
        ["MSVA (ours)", "Swin-B", "90.1", "48.7", "43.6"],
        ["MSVA-L (ours)", "Swin-L", "201.5", "51.2", "45.8"],
    ]
    y = draw_table(doc, p, y, rows)

    y += 24
    y = put(p, y, "3.2 Ablation study", size=11.5, bold=True)
    y = draw_table(
        doc,
        p,
        y,
        [
            ["Variant", "Scale tokens", "Cross-attn", "mIoU"],
            ["A", "-", "-", "45.2"],
            ["B", "yes", "-", "47.1"],
            ["C", "yes", "yes", "48.7"],
        ],
    )

    # 插图 1：柱状图（画在临时页上再作为图片插入，模拟真实插图）
    fig1 = _bar_chart(
        ["Baseline", "+Decoder", "MSVA", "MSVA-L"],
        [45.2, 46.9, 48.7, 51.2],
        "mIoU on ADE20K",
    )
    rect = fitz.Rect(60, y + 10, 60 + 340, y + 10 + 250)
    p.insert_image(rect, pixmap=fig1)
    y = put(p, y + 275, "Figure 1: mIoU comparison on ADE20K. MSVA adds only 2.1M parameters "
                        "but improves mIoU by 3.5 points over the baseline.", size=9.5)

    # ---------------- 第 4 页：第二张图 + 结论 ----------------
    p = new_page()
    y = 80
    y = put(p, y, "3.3 Parameter efficiency", size=11.5, bold=True)
    fig2 = _bar_chart(
        ["Baseline", "+Decoder", "MSVA"],
        [41.3, 42.5, 43.6],
        "Mask AP on COCO",
    )
    rect = fitz.Rect(60, y, 60 + 340, y + 250)
    p.insert_image(rect, pixmap=fig2)
    y = put(p, y + 275, "Figure 2: Mask AP versus trainable parameters on COCO. MSVA reaches "
                        "the best accuracy with the fewest trainable parameters.", size=9.5)
    y += 18
    y = put(p, y, "4. Conclusion", size=13, bold=True)
    for line in _wrap(
        "MSVA shows that a frozen backbone can be adapted for dense prediction with "
        "scale-aware tokens and a shared cross-attention bottleneck. We hope the "
        "parameter-efficient design inspires future work on adapting large pretrained models.",
        88,
    ):
        y = put(p, y, line)


def draw_table(doc, page, y, rows):
    """画一个带网格线的表格，让 find_tables 能识别。"""
    import fitz

    x0, col_w, row_h = 60, 105, 22
    x = x0
    width = col_w * len(rows[0])
    height = row_h * len(rows)
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            page.insert_text(
                (x + c * col_w + 6, y + r * row_h + 15),
                cell,
                fontsize=9.5,
                fontname="helv" if r == 0 else "helv",
                color=(0.05, 0.05, 0.1),
            )
    for i in range(len(rows) + 1):
        yy = y + i * row_h
        page.draw_line((x, yy), (x + width, yy), color=(0.4, 0.45, 0.55), width=0.8)
    for j in range(len(rows[0]) + 1):
        xx = x + j * col_w
        page.draw_line((xx, y), (xx, y + height), color=(0.4, 0.45, 0.55), width=0.8)
    return y + height + 10


def _bar_chart(labels, values, title):
    import fitz

    w, h = 680, 500
    tmp = fitz.open()
    page = tmp.new_page(width=w, height=h)
    page.draw_rect(fitz.Rect(0, 0, w, h), color=(1, 1, 1), fill=(1, 1, 1))
    page.insert_text((24, 34), title, fontsize=16, fontname="helv", color=(0.1, 0.1, 0.15))

    base_y, top_y, left, slot = 430, 90, 70, (w - 100) // len(values)
    page.draw_line((left, base_y), (w - 30, base_y), color=(0.3, 0.3, 0.35), width=1.4)
    page.draw_line((left, base_y), (left, top_y), color=(0.3, 0.3, 0.35), width=1.4)

    vmax = max(values) * 1.1
    for i, (label, value) in enumerate(zip(labels, values)):
        bh = int((base_y - top_y) * value / vmax)
        x = left + i * slot + 16
        page.draw_rect(
            fitz.Rect(x, base_y - bh, x + slot - 40, base_y),
            color=(0.36, 0.40, 0.90),
            fill=(0.42, 0.46, 0.94),
        )
        page.insert_text((x, base_y - bh - 8), f"{value}", fontsize=12, color=(0.15, 0.15, 0.2))
        page.insert_text((x, base_y + 20), label, fontsize=11, color=(0.2, 0.2, 0.25))
    pix = page.get_pixmap(dpi=150)
    tmp.close()
    return pix


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", nargs="?", default="data/samples/msva.pdf")
    parser.add_argument("--title", default="Multi-Scale Vision Adapter for Dense Prediction")
    parser.add_argument("--authors", default="Anonymous Authors · CVPR 2026 · Anonymous University")
    args = parser.parse_args()

    import fitz

    doc = fitz.open()
    doc.set_metadata({"title": args.title, "author": args.authors})
    build(doc, args.title, args.authors)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    print(f"[ok] 已生成合成论文 PDF：{out}（4 页，含 2 张柱状图与 2 个表格）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
