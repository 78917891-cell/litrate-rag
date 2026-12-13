"""证据来源标记：这条证据的结论是「看图看出来的」还是「读正文读出来的」。

借鉴点：paper-qa 的多模态摘要里带一个 `used_images` 标志，声明本次摘要到底有没有用到图。
Literag 的问题比它更具体，也更需要标：`Citation` 自带 `image_url`，界面上一显示缩略图，
读者就会默认「结论来自那张图」；但 VLM 没真读图时（未配置、读图失败、降级模式），
结论其实只来自图注文字。不标出来，就是在暗示一个不存在的证据强度。

所以这里给每条证据落两个字段：
- `source_kind`：`text` / `figure_caption` / `figure_image` / `table` / `formula`，
  `figure_caption` 与 `figure_image` 的区别是本模块存在的全部理由；
- `used_images`：paper-qa 同名标志，纯布尔，方便前端与评测脚本直接过滤「有多少条结论真的看了图」。

纯规则、零模型，stub 环境同样生效。
"""

from __future__ import annotations

from app.schemas.chat import Evidence

SOURCE_TAGGING_VERSION = "source-tag-v1"

# 顺序即 summary_line 里的展示顺序
SOURCE_KINDS = ("text", "figure_image", "figure_caption", "table", "formula")
_LABELS = {
    "text": "正文",
    "figure_image": "看图",
    "figure_caption": "图注",
    "table": "表格",
    "formula": "公式",
}


def source_kind_of(ev: Evidence) -> str:
    """按元素类型 + 是否真读了图，判一个来源标签。"""
    element = (ev.element_type or "text").strip().lower()
    if element == "figure":
        # 有 vlm_note 才算真读了图；只是把图注文字塞进 prompt 不算
        return "figure_image" if (ev.vlm_note or "").strip() else "figure_caption"
    if element in ("table", "formula", "text"):
        return element
    return "text"


def tag_evidence_sources(evidences: list[Evidence], *, enabled: bool = True) -> dict:
    """就地给证据写 `source_kind` / `used_images`，返回可直接进响应与轨迹的报告。

    关闭时把两个字段清空而不是留着上一次的旧值——同一个 Evidence 对象可能在
    反思重试里被复用，残留标签比没有标签更容易误导。
    """
    counts: dict[str, int] = {}
    for ev in evidences:
        if not enabled:
            ev.source_kind = ""
            ev.used_images = False
            continue
        kind = source_kind_of(ev)
        ev.source_kind = kind
        ev.used_images = kind == "figure_image"
        counts[kind] = counts.get(kind, 0) + 1

    return {
        "version": SOURCE_TAGGING_VERSION,
        "enabled": enabled,
        "total": len(evidences),
        "counts": counts,
        "used_images": counts.get("figure_image", 0),
    }


def summary_line(report: dict) -> str:
    """给检索轨迹用的一行人话。"""
    if not report or not report.get("enabled"):
        return "已关闭 → 不标记证据来源"
    total = report.get("total", 0)
    if not total:
        return f"{SOURCE_TAGGING_VERSION}: 无证据可标记"
    counts = report.get("counts") or {}
    parts = [f"{_LABELS.get(k, k)} {counts[k]}" for k in SOURCE_KINDS if counts.get(k)]
    return f"{SOURCE_TAGGING_VERSION}: 标记 {total} 条（{' / '.join(parts)}）"


__all__ = [
    "SOURCE_TAGGING_VERSION",
    "SOURCE_KINDS",
    "source_kind_of",
    "tag_evidence_sources",
    "summary_line",
]
