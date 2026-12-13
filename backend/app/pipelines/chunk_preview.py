"""切块预览与 A/B 对比：入库前先看「这么切会切成什么样」（借鉴 ragvia 的 chunk preview）。

ragvia 的切块预览给 `count/avg/p10/p90` 加 `coverage_ratio`、`overlap_waste_ratio`、`gap_count`
三类「切坏了的信号」，并支持同一文档两组参数 A/B 对比。

**Literal 原先的问题**：分块参数是写死的，`reindex` 只能整体重建，没有「先预览再决定」这条路。
调 `MAX_CHILD_CHARS` 之前没人知道会切成 33 块还是 90 块、会不会切漏、overlap 浪费多少。

口径说明（重要）：这里算的是**句级覆盖**，不是字符级偏移。
理由是 `build_chunks` 不产出原文字符偏移，硬凑偏移要改分块器核心路径，风险大于收益；
而「切漏了没 / 切碎没 / 重复了多少」用句级口径已经足够判断，且**可手工复核**：
打开论文数一数第 3 节有几句话、有几句话整句进了块里，就能验算 `coverage_ratio`。
"""
from __future__ import annotations

import math
import re
from collections import Counter

from app.domain.entities import Element, ElementType
from app.pipelines.chunking import (
    DEFAULT_CHUNK_PARAMS,
    ChunkParams,
    _context_header,
    build_chunks,
)

# 与分块器 flush() 的丢弃门限一致：短于这个长度的片段根本不会进块，
# 把它们算进「原文单元」会让覆盖率永远上不去，属于口径错误。
MIN_UNIT_CHARS = 12
SAMPLE_LIMIT = 5
# 覆盖率与重叠浪费共用的「单元」切分：真句子，而不是分块器那种「合并到 max_chars」的组。
# 两个理由：
# 1. 单元粒度若跟着 --chunk-size 变，A/B 的覆盖率分母就不同了，Δ 没有意义（实测 11 vs 12 个单元）；
# 2. 单元必须能塞进一个块里，「整句是否完整进块」才是可判断的问题——用合并组的话，
#    组比块长时永远判不出覆盖，覆盖率会直接塌成 0。
# 比分块器多认一条「句号后紧跟 CJK 字符」：中文正文句号后面通常不带空格。
UNIT_SPLIT_RE = re.compile(r"(?<=[.!?。！？；;])(?:\s+|(?=[\u4e00-\u9fff（(《【]))")


def _norm(text: str) -> str:
    """空白归一：块内句子用空格拼，原文句子可能带换行，不归一就永远匹配不上。"""
    return " ".join((text or "").split())


def _units_of_text(text: str) -> list[str]:
    out: list[str] = []
    for piece in UNIT_SPLIT_RE.split(text or ""):
        body = _norm(piece)
        if len(body) >= MIN_UNIT_CHARS:
            out.append(body)
    return out


def original_units(elements: list[Element]) -> list[dict]:
    """把原文拆成「单元」：正文按句，图/表/公式整体算一个单元。"""
    units: list[dict] = []
    for el in elements:
        if el.element_type is ElementType.text:
            for body in _units_of_text(el.text or ""):
                units.append({"kind": "text", "page": el.page, "text": body})
        else:
            body = _norm(el.caption or el.text or "")
            if body:
                units.append({"kind": el.element_type.value, "page": el.page, "text": body})
    return units


def _chunk_body(text: str, title: str, section_path: str) -> str:
    """去掉块首的索引上下文头（标题 + 章节路径）。

    必须去掉：那个头在同一个章节的每个块里都出现，不去掉会被算成大面积「重复收录」，
    把真正的 overlap 浪费淹掉，指标直接失真。
    """
    body = _norm(text)
    header = _norm(_context_header(title, section_path))
    if header and body.startswith(header):
        body = body[len(header):].strip()
    return body



def _boundary_overlap(a: str, b: str, cap: int = 800) -> int:
    """A 的后缀与 B 的前缀最长共同长度 = 这一对块之间重复收录的字符数。

    逐长度从长到短试，撞上就返回：重叠通常几十到一两百字，实际只跑几次比较，
    而 `endswith` 是 C 层实现，几千次也不慢。
    """
    top = min(len(a), len(b), cap)
    for n in range(top, 0, -1):
        if a.endswith(b[:n]):
            return n
    return 0


def _percentile(values: list[int], q: float) -> int:
    """最近秩法（nearest rank）取分位数，可手算复核。

    秩 = ceil(q × n)，下标再减 1。样本 [10,20,30,40]：p10 秩 1 → 10，
    p50 秩 2 → 20，p90 秩 4 → 40。**刻意不用「q×(n−1) 四舍五入」那种内插下标**：
    4 个样本时它会把 p50 算成 30，中位数偏到偏上位置，看数据的人第一眼就会觉得不对。
    """
    if not values:
        return 0
    ordered = sorted(values)
    idx = math.ceil(q * len(ordered)) - 1
    return ordered[max(0, min(len(ordered) - 1, idx))]


def _length_stats(values: list[int]) -> dict:
    if not values:
        return {"avg": 0, "p10": 0, "p50": 0, "p90": 0, "min": 0, "max": 0, "total": 0}
    return {
        "avg": int(round(sum(values) / len(values))),
        "p10": _percentile(values, 0.10),
        "p50": _percentile(values, 0.50),
        "p90": _percentile(values, 0.90),
        "min": min(values),
        "max": max(values),
        "total": sum(values),
    }


def preview(
    elements: list[Element],
    paper_id: str,
    title: str = "",
    params: ChunkParams | None = None,
) -> dict:
    """跑真实分块器并给出统计。不做任何近似模拟——预览说的就是入库会得到的。"""
    p = params or DEFAULT_CHUNK_PARAMS
    chunks = build_chunks(elements, paper_id, title=title, params=p)
    children = [c for c in chunks if c.role == "child"]
    parents = [c for c in chunks if c.role == "parent"]

    units = original_units(elements)
    haystacks = [_norm(c.text) for c in children]
    covered = [False] * len(units)
    for hay in haystacks:
        for i, unit in enumerate(units):
            if unit["text"] and unit["text"] in hay:
                covered[i] = True

    covered_count = sum(1 for flag in covered if flag)
    # 连续未覆盖段数：用来区分「零星漏一句」与「整节都没进块」
    gap_count, largest_gap, run = 0, 0, 0
    for flag in covered:
        if flag:
            if run:
                gap_count += 1
                largest_gap = max(largest_gap, run)
                run = 0
        else:
            run += 1
    if run:
        gap_count += 1
        largest_gap = max(largest_gap, run)

    char_lengths = [len(c.text) for c in children]
    by_element = Counter(c.element_type.value for c in children)

    # 重叠浪费：块首承接上一块末尾而重复收录的字符，占全部子块正文字符的比例。
    # 两处口径坑，都踩过：
    # 1. 只按「整句重复」统计会漏——overlap 是 `last[-overlap:]`，末句超长时带过去的是
    #    半句，另一半永远对不上，浪费恒报 0；
    # 2. 直接比块全文会把「章节索引头」算成重复——那个头同章节每块都有，会把真浪费淹掉。
    # 所以按「相邻两块：A 的后缀与 B 的前缀最长共同长度」量，去头之后再比。
    bodies = [
        (c.section_path, _chunk_body(c.text, title, c.section_path))
        for c in children
        if c.element_type is ElementType.text
    ]
    body_chars = sum(len(body) for _, body in bodies)
    dup_chars, overlap_pairs = 0, 0
    for (sec_a, a), (sec_b, b) in zip(bodies, bodies[1:]):
        if sec_a != sec_b:
            continue  # 跨章节本来就是独立块，不该有承接
        carried = _boundary_overlap(a, b)
        if carried:
            dup_chars += carried
            overlap_pairs += 1

    stats = {
        "chunks": len(chunks),
        "parents": len(parents),
        "children": len(children),
        "by_element": dict(by_element),
        "chars": _length_stats(char_lengths),
        "tokens_est": {
            "avg": int(round(sum(c.token_estimate for c in children) / len(children))) if children else 0,
            "total": sum(c.token_estimate for c in children),
        },
        "units": len(units),
        "covered_units": covered_count,
        "coverage_ratio": round(covered_count / len(units), 4) if units else 1.0,
        "overlap_waste_ratio": round(dup_chars / body_chars, 4) if body_chars else 0.0,
        "overlap_pairs": overlap_pairs,
        "dup_chars": dup_chars,
        "gap_count": gap_count,
        "largest_gap": largest_gap,
    }
    return {
        "paper_id": paper_id,
        "title": title,
        "params": {
            "child_chars": p.child_chars,
            "child_overlap": p.child_overlap,
            "parent_chars": p.parent_chars,
        },
        "stats": stats,
        "samples": [
            {
                "chunk_id": c.chunk_id,
                "role": c.role,
                "page": c.page,
                "element_type": c.element_type.value,
                "chars": len(c.text),
                "text": _norm(c.text)[:140],
            }
            for c in children[:SAMPLE_LIMIT]
        ],
        # 供 A/B 内容重合度用；CLI 不打印（一篇论文量级几十 KB）
        "chunk_texts": haystacks,
    }


def compare_previews(a: dict, b: dict) -> dict:
    """A/B 对比：统计差值 + 块内容多重集重合度。

    用多重集而不是集合：同一段文本出现两次（重复块）在切块里是真实缺陷，
    用集合会把「A 有 3 个重复块」压成 1 个，看不见。
    """
    sa, sb = a["stats"], b["stats"]
    deltas: dict[str, dict] = {}
    for key in ("chunks", "children", "units", "covered_units", "gap_count", "largest_gap"):
        deltas[key] = {"a": sa.get(key, 0), "b": sb.get(key, 0), "delta": sb.get(key, 0) - sa.get(key, 0)}
    for key in ("avg", "p90", "max"):
        before, after = (sa.get("chars") or {}).get(key, 0), (sb.get("chars") or {}).get(key, 0)
        deltas[f"chars_{key}"] = {"a": before, "b": after, "delta": after - before}
    for key in ("coverage_ratio", "overlap_waste_ratio"):
        before, after = sa.get(key, 0.0), sb.get(key, 0.0)
        deltas[key] = {"a": before, "b": after, "delta": round(after - before, 4)}

    ca = Counter(a.get("chunk_texts") or [])
    cb = Counter(b.get("chunk_texts") or [])
    same = sum((ca & cb).values())
    union = sum((ca | cb).values())
    return {
        "params_a": a["params"],
        "params_b": b["params"],
        "deltas": deltas,
        "content": {
            "same_blocks": same,
            "only_a": sum(ca.values()) - same,
            "only_b": sum(cb.values()) - same,
            "jaccard": round(same / union, 4) if union else 1.0,
        },
    }


def format_preview(result: dict, label: str = "参数") -> list[str]:
    s = result["stats"]
    p = result["params"]
    chars, tokens = s["chars"], s["tokens_est"]
    lines = [
        f"{label}：{p['child_chars']} / overlap {p['child_overlap']} / parent {p['parent_chars']}",
        f"  块数 {s['chunks']}（父 {s['parents']} / 子 {s['children']}"
        + (
            "；" + " / ".join(f"{k} {v}" for k, v in sorted(s["by_element"].items()))
            if s["by_element"]
            else ""
        )
        + "）",
        f"  子块字符：avg {chars['avg']} / p10 {chars['p10']} / p50 {chars['p50']}"
        f" / p90 {chars['p90']} / max {chars['max']}（合计 {chars['total']}）",
        f"  估算 tokens：avg {tokens['avg']} / 合计 {tokens['total']}",
        f"  覆盖率 {s['coverage_ratio']:.2%}（{s['covered_units']}/{s['units']} 个原文单元进块）"
        f"，空洞 {s['gap_count']} 段（最长 {s['largest_gap']} 单元）",
        f"  重叠浪费 {s['overlap_waste_ratio']:.2%}"
        f"（{s['overlap_pairs']} 处块间接头，重复 {s['dup_chars']} 字）",
    ]
    return lines


def format_compare(result: dict) -> list[str]:
    lines = ["", "=== A/B 对比 ==="]
    label = {
        "chunks": "总块数",
        "children": "子块数",
        "units": "原文单元",
        "covered_units": "覆盖单元",
        "gap_count": "空洞段数",
        "largest_gap": "最长空洞",
        "chars_avg": "子块均长",
        "chars_p90": "子块 p90",
        "chars_max": "子块最长",
        "coverage_ratio": "覆盖率",
        "overlap_waste_ratio": "重叠浪费",
    }
    for key, item in result["deltas"].items():
        mark = "" if item["delta"] == 0 else (" ↑" if item["delta"] > 0 else " ↓")
        lines.append(f"  {label.get(key, key):10s} {item['a']:>8} → {item['b']:<8} Δ{item['delta']}{mark}")
    c = result["content"]
    lines.append(
        f"  块内容重合  {c['same_blocks']} 块完全一致"
        f"（Jaccard {c['jaccard']:.2%}；仅 A 有 {c['only_a']} 块，仅 B 有 {c['only_b']} 块）"
    )
    lines.append("  判读：覆盖率下降＝切漏，空洞变大＝整节没进块，重叠浪费上升＝白花检索预算")
    return lines


__all__ = [
    "MIN_UNIT_CHARS",
    "original_units",
    "preview",
    "compare_previews",
    "format_preview",
    "format_compare",
]
