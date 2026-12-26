"""创新点线索扫描（参照 MethodDraw 的「沿真实依赖找主线 + 删减测试」本地化）。

MethodDraw 找创新点不靠模型自由发挥，而是一套可复核的动作：
* 从方法描述里找「和常规做法相比改变了什么」——对比、提出、机制线索；
* 从公式里读运算对象、作用轴、条件与结果，公式机制本身就是候选；
* 用消融/评测差值检验这个改动是否真的带来变化，没有数值就只当表述线索；
* 用删减判断重要性：拿掉后图退化成常规流程的才是主路径，其余压成接口或移入图注；
* 输出方法图骨架、决定性操作、可省略清单与成品图复核问题。

这里改写成 Literag 的离线纯规则扫描，不判断新颖性、不替代检索与同行评审：
所有候选都带来源位置与证据锚点状态，缺证据/缺数值的断言显式标注 caution。
"""
from __future__ import annotations

import math
import re
from typing import Any

from app.pipelines.formula_figure import (
    MECHANISMS,
    FormulaError,
    parse_formula,
)

INNOVATION_SCAN_VERSION = "innovation-scan-lex-v1"

NOVELTY_CUES = (
    "we propose", "we present", "we introduce", "we design", "our method", "our approach",
    "our key", "our main", "novel", "for the first time", "this paper proposes",
    "本文提出", "我们提出", "本文设计", "核心创新", "主要贡献", "创新点", "贡献在于", "首次",
)
CONTRAST_CUES = (
    "unlike", "instead of", "rather than", "in contrast", "compared with", "compared to",
    "different from", "whereas", "different", "不同于", "而不是", "而非", "相比传统",
    "与常规", "区别于", "传统方法", "现有方法", "不同",
)
MECH_CUES: list[tuple[str, tuple[str, ...]]] = [
    ("反馈/迭代", ("feedback", "iterate", "iteration", "loop", "reuse", "again", "second pass",
                 "two-pass", "two pass", "反馈", "迭代", "循环", "第二遍", "两遍", "重来", "复用")),
    ("门控/加权", ("gate", "gating", "weighted", "weight", "blend", "mix", "加权", "门控", "权重", "混合")),
    ("掩码/选择", ("mask", "masked", "select", "selection", "argmax", "top-k", "topk", "route",
                 "routing", "sparse", "掩码", "选择", "路由", "稀疏", "筛选")),
    ("对齐/匹配", ("align", "match", "correspond", "pair", "对齐", "对应", "匹配", "配对")),
    ("归一化", ("normaliz", "renorm", "softmax", "layer norm", "归一化", "重归一", "标准化")),
    ("共享/冻结", ("shared", "share", "frozen", "stop-gradient", "stop gradient", "detach",
                 "共享", "冻结", "停止梯度", "参数复用")),
    ("双路/对抗", ("dual", "two-branch", "two branch", "two-pass", "adversarial", "opposed",
                 "min-max", "minmax", "双路", "双分支", "两遍", "双目标", "对抗", "此消彼长")),
    ("残差/旁路", ("residual", "skip", "bypass", "delta", "difference", "残差", "旁路", "直通", "差值")),
    ("记忆/状态", ("memory", "state", "history", "cache", "memory bank", "记忆", "状态", "历史", "缓存")),
    ("检索/召回", ("retriev", "recall", "dense", "sparse retrieval", "bm25", "检索", "召回")),
]

FORMULA_SIGNALS: dict[str, tuple[str, ...]] = {
    "residual_gate": ("残差/旁路", "门控/加权"),
    "weighted_update": ("门控/加权",),
    "triplet_margin": ("边界/间隔",),
    "masked_attention": ("掩码/选择", "归一化"),
    "topk_routing": ("掩码/选择", "归一化", "稀疏路由"),
    "distance_selection": ("掩码/选择", "度量/距离"),
    "local_filter": ("局部算子",),
    "generic_expression": (),
}

ENCODING_BY_MECH: dict[str, str] = {
    "反馈/迭代": "沿时间或迭代步展开：把旧状态与下一步输入放在回路两侧，标出返回箭头真正更新的对象与时机",
    "门控/加权": "同一基线两侧画直通路径与修正路径，差值带符号，门控值紧贴乘法节点，结果与基线共用坐标",
    "掩码/选择": "把同一组候选排成一列，先显示打分/距离条，再标出被选项进入哪一格；硬选择与软加权分开画",
    "对齐/匹配": "让同一对象在前后位置或两个视图保持同名标记与同一坐标，用无箭头引线或虚线对应，避免读成新的计算",
    "归一化": "显示归一化发生在哪一轴、哪些位置被计入分母，掩码或置零项要与可见项在视觉上可区分",
    "共享/冻结": "用共享轮廓或再次调用标出共享参数；冻结/停止梯度处用截断符号或不同线型，避免读成普通前向流",
    "双路/对抗": "两条支路各占一行，共享同一误差或同一批次；方向相反的箭头必须标注是优化方向而非数据流",
    "残差/旁路": "基线直通路径画粗、旁路修正画细；在门控为零的示例上验证结果确实回到基线",
    "记忆/状态": "沿时间铺开槽位，标清读写位置、下一步输入与历史中保留/被改写的部分",
    "检索/召回": "把查询与候选放在同一行，显示打分、截断与融合各自作用在哪些候选上",
    "边界/间隔": "用同一距离刻度画出正样本、间隔边界与负样本，惩罚区间只在间隔被违反时出现",
    "局部算子": "框出参与运算的同一窗口，让核权重与输入单元逐项对应，再指向输出位置",
    "度量/距离": "让查询点与候选共享坐标系，到各候选的距离并排成条，标出 argmin 选中的候选",
}

GENERIC_ENCODING = "把被改变的算子放在主路径中间，左右两侧用同一对象的前后状态对齐，并标出最短的必要记号与约束"

OVERCLAIM_WORDS = (
    "显著", "大幅", "优于", "提升", "降低", "更快", "更好", "outperform", "significant",
    "improve", "improves", "gain", "reduce", "reduces", "faster", "better",
)
PRIORITY_WORDS = ("first", "for the first time", "unprecedented", "首创", "首次", "前所未有", "首次提出")
ABSOLUTE_WORDS = ("所有", "任何", "必然", "always", "all cases", "任意", "完全解决")

ROUTINE_CUES = (
    "adamw", "adam", "sgd", "batch size", "learning rate", "hyperparameter", "random seed",
    "seed", "padding", "pad", "epoch", "hidden", "dropout", "weight decay", "momentum",
    "学习率", "超参数", "随机种子", "填充", "训练轮", "批量大小", "参数设置", "实现细节",
    "典型窗口", "隐藏宽度", "优化器", "权重衰减", "正则化系数",
)

_ANCHOR_RE = re.compile(r"\[E\d+\]")
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|(?<=\.)\s+(?=[A-Z0-9\u4e00-\u9fff])")
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*•]\s+|\d+[.)、]\s*|（\d+）\s*)")


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())


def _short(text: str, limit: int = 42) -> str:
    text = _clean(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _split_units(text: str) -> list[dict]:
    units: list[dict] = []
    section = ""
    buf: list[str] = []
    line_no = 0

    def flush() -> None:
        if not buf:
            return
        paragraph = " ".join(buf)
        buf.clear()
        for sent in _SENT_SPLIT_RE.split(paragraph):
            s = _clean(sent)
            if len(s) < 4:
                continue
            units.append({"index": len(units), "line": line_no, "section": section, "text": s})

    for raw in str(text or "").splitlines():
        line_no += 1
        line = raw.strip()
        if not line or line.startswith("```"):
            flush()
            continue
        if line.startswith("#"):
            flush()
            section = line.lstrip("#").strip()
            continue
        line = _LIST_PREFIX_RE.sub("", line)
        if not line:
            continue
        buf.append(line)
    flush()
    return units


def _match_cues(low: str, cues: tuple[str, ...]) -> list[str]:
    return [c for c in cues if c.lower() in low]


def _match_mechanisms(low: str) -> list[tuple[str, list[str]]]:
    out = []
    for label, cues in MECH_CUES:
        hits = _match_cues(low, cues)
        if hits:
            out.append((label, hits))
    return out


def _prepare_formulas(formulas: list[str], units: list[dict]) -> tuple[list[dict], list[str]]:
    prepared: list[dict] = []
    warnings: list[str] = []
    for i, raw in enumerate(formulas or []):
        formula = str(raw or "").strip()
        if not formula:
            continue
        entry: dict[str, Any] = {"index": i + 1, "formula": formula, "parse_ok": False,
                                 "mechanism": "generic_expression", "signals": [], "symbols": []}
        try:
            parsed = parse_formula(formula)
            mech = parsed.get("mechanism_hint") or "generic_expression"
            entry.update({
                "parse_ok": True,
                "mechanism": mech,
                "signals": list(FORMULA_SIGNALS.get(mech, ())),
                "symbols": parsed.get("symbols", []),
                "operators": parsed.get("operators", []),
                "label": MECHANISMS.get(mech, mech),
            })
            if mech == "generic_expression":
                entry["note"] = "可解析但未识别出专用机制；按通用表达式处理"
        except FormulaError as exc:
            entry["error"] = str(exc)
            warnings.append(f"公式 {i + 1} 无法解析，未参与扫描：{exc}")
        # 与句子做弱匹配：符号或信号短语出现
        hay = _clean(formula).casefold()
        matched_units = []
        for u in units:
            low_u = u["text"].casefold()
            sym_hit = any(len(s) >= 1 and (re.search(rf"(?<![A-Za-z0-9_]){re.escape(s)}(?![A-Za-z0-9_])", u["text"])
                                           or (not s.isascii() and s in u["text"]))
                          for s in entry.get("symbols", []))
            phrase_hit = any(sig in u["text"] for sig in entry["signals"])
            if sym_hit or phrase_hit or (entry.get("mechanism") != "generic_expression" and hay and False):
                matched_units.append(u["index"])
        entry["matched_units"] = matched_units
        prepared.append(entry)
    return prepared, warnings


def _normalize_ablation(item: dict, idx: int) -> dict:
    if not isinstance(item, dict):
        raise ValueError(f"ablations[{idx}] 必须是对象")
    component = _clean(item.get("component") or "")
    metric = _clean(item.get("metric") or "")
    if not component:
        raise ValueError(f"ablations[{idx}].component 不能为空")
    if not metric:
        raise ValueError(f"ablations[{idx}].metric 不能为空")
    try:
        baseline = float(item["baseline"])
        variant = float(item["variant"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"ablations[{idx}] 需要数值 baseline 与 variant") from exc
    if not (math.isfinite(baseline) and math.isfinite(variant)):
        raise ValueError(f"ablations[{idx}] 的 baseline / variant 必须是有限数值")
    higher = bool(item.get("higher_is_better", True))
    delta = variant - baseline
    improved = delta > 1e-12 if higher else delta < -1e-12
    relative = (delta / abs(baseline) * 100.0) if baseline != 0 else None
    source = _clean(item.get("source") or f"ablation:{idx + 1}")
    return {
        "component": component,
        "metric": metric,
        "baseline": baseline,
        "variant": variant,
        "higher_is_better": higher,
        "delta": round(delta, 10),
        "relative_percent": round(relative, 4) if relative is not None else None,
        "improved": improved,
        "source": source,
    }


def _component_tokens(component: str) -> list[str]:
    low = component.casefold()
    ascii_words = [w for w in re.findall(r"[a-z0-9_]{3,}", low)]
    cjk_chunks = [c for c in re.findall(r"[\u4e00-\u9fff]{2,}", low)]
    tokens: list[str] = []
    for tok in ascii_words + cjk_chunks:
        if tok not in tokens:
            tokens.append(tok)
    return tokens


def _ablation_matches(ablation: dict, sentence: str) -> bool:
    low = sentence.casefold()
    for tok in _component_tokens(ablation["component"]):
        if tok in low:
            return True
    return False


def _evidence_map(evidence_blocks: list[Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for i, block in enumerate(evidence_blocks or [], start=1):
        if isinstance(block, dict):
            eid = str(block.get("evidence_id") or block.get("id") or f"E{i}").strip("[]")
            out[eid] = _clean(block.get("text") or block.get("content") or "")
        else:
            text = _clean(block)
            m = re.match(r"^\[(E\d+)\]\s*(.+)$", text)
            if m:
                out[m.group(1)] = m.group(2)
            else:
                out[f"E{i}"] = text
    return out


def scan_method_innovation(
    method_text: str,
    *,
    formulas: list[str] | None = None,
    ablations: list[dict] | None = None,
    evidence_blocks: list[Any] | None = None,
    title: str = "",
) -> dict:
    """扫描方法文本中的候选创新点，并给出方法图骨架与复核清单。"""
    text = str(method_text or "").strip()
    if not text:
        raise ValueError("method_text 不能为空")
    units = _split_units(text)
    if not units:
        raise ValueError("method_text 中没有可扫描的句子")
    formula_entries, formula_warnings = _prepare_formulas(list(formulas or []), units)
    ablation_entries = [_normalize_ablation(a, i) for i, a in enumerate(ablations or [])]
    evidence = _evidence_map(evidence_blocks)

    # 公式附到句子
    formula_by_unit: dict[int, list[dict]] = {}
    for fe in formula_entries:
        for ui in fe.get("matched_units", []):
            formula_by_unit.setdefault(ui, []).append(fe)

    candidates: list[dict] = []
    order = 0
    for u in units:
        sent = u["text"]
        low = sent.casefold()
        novelty_hits = _match_cues(low, NOVELTY_CUES)
        contrast_hits = _match_cues(low, CONTRAST_CUES)
        mech_hits = _match_mechanisms(low)
        feat_formulas = formula_by_unit.get(u["index"], [])
        formula_single = [f for f in feat_formulas if f.get("mechanism") not in (None, "generic_expression")]

        # 可用的消融匹配（含未改善的，用于提示）
        matched_all: list[dict] = []
        for ab in ablation_entries:
            if _ablation_matches(ab, sent):
                matched_all.append(ab)
        improved_abs = [a for a in matched_all if a["improved"]]

        strong = bool(novelty_hits or contrast_hits or formula_single or improved_abs)
        if not strong and len(mech_hits) < 2:
            continue

        mech_labels = [label for label, _ in mech_hits]
        symbols = []
        for f in feat_formulas:
            for s in f.get("symbols", []):
                if s not in symbols:
                    symbols.append(s)

        evidence_ids = sorted({m[1:-1] for m in _ANCHOR_RE.findall(sent)},
                              key=lambda x: int(x[1:]))
        score = 0.0
        if novelty_hits:
            score += 1.2
        if contrast_hits:
            score += 1.8
        if mech_hits:
            score += min(1.5, 0.5 * len(mech_hits))
        if formula_single:
            score += min(1.6, 0.8 * len(formula_single))
        if improved_abs:
            score += min(2.0, 0.9 * len(improved_abs) * 2)
        if evidence_ids:
            score += 0.5
        heading_boost = bool(re.search(r"创新|贡献|方法|method|contribution|approach", u["section"], re.I))
        if heading_boost:
            score += 0.3

        cautions: list[str] = []
        if not evidence_ids:
            cautions.append("未绑定 [E*] 证据锚点：仅为表述线索，不能直接当作贡献声明")
        if _match_cues(low, PRIORITY_WORDS):
            cautions.append("含首创/优先权类措辞：需独立检索核实，避免过度宣称")
        if _match_cues(low, ABSOLUTE_WORDS):
            cautions.append("含绝对化措辞：请核对适用条件与反例")
        if _match_cues(low, OVERCLAIM_WORDS) and not improved_abs:
            cautions.append("含效果断言但未匹配到可核对数值：请补充消融/评测证据，或改为描述性表述")

        candidates.append({
            "id": "",
            "kind": "text",
            "sentence": sent,
            "short": _short(sent, 40),
            "source": f"{u['section'] + ' · ' if u['section'] else ''}L{u['line']}",
            "order": order,
            "score": round(score, 3),
            "level": "context",
            "cues": {
                "novelty": novelty_hits,
                "contrast": contrast_hits,
                "mechanisms": [{"label": label, "hits": hits} for label, hits in mech_hits],
            },
            "mechanisms": mech_labels,
            "formula_refs": [{"index": f["index"], "formula": f["formula"],
                              "mechanism": f["mechanism"], "label": f.get("label", "")}
                             for f in feat_formulas],
            "symbols": symbols,
            "evidence_ids": evidence_ids,
            "evidence_present": {eid: (eid in evidence) for eid in evidence_ids} if evidence else {},
            "ablations": matched_all,
            "cautions": cautions,
        })
        order += 1

    # 公式本身作为候选（文本未提到机制时补充）
    for fe in formula_entries:
        if not fe.get("parse_ok") or fe.get("mechanism") == "generic_expression":
            continue
        if fe.get("matched_units"):
            continue
        score = 1.4 + 0.0
        cautions = ["来自公式结构的机制线索：需在正文中找到对应的动机与效果证据，不能仅凭公式断言贡献"]
        candidates.append({
            "id": "",
            "kind": "formula",
            "sentence": f"公式表明的机制：{fe.get('label', fe['mechanism'])}（{fe['formula']}）",
            "short": _short(f"公式机制：{fe.get('label', fe['mechanism'])}", 40),
            "source": f"formula:{fe['index']}",
            "order": order,
            "score": round(score, 3),
            "level": "context",
            "cues": {"novelty": [], "contrast": [], "mechanisms": [
                {"label": _, "hits": []} for _ in fe.get("signals", [])
            ]},
            "mechanisms": list(fe.get("signals", [])),
            "formula_refs": [{"index": fe["index"], "formula": fe["formula"],
                              "mechanism": fe["mechanism"], "label": fe.get("label", "")}],
            "symbols": list(fe.get("symbols", [])),
            "evidence_ids": [],
            "evidence_present": {},
            "ablations": [],
            "cautions": cautions,
        })
        order += 1

    candidates.sort(key=lambda c: (-c["score"], c["order"]))
    for i, c in enumerate(candidates):
        c["id"] = f"INN{i + 1}"
        c["level"] = "primary" if i == 0 else ("support" if i <= 2 else "context")
    # 仅保留前 6 条，避免噪声
    candidates = candidates[:6]
    # 重新编号级别（若截断）
    for i, c in enumerate(candidates):
        c["level"] = "primary" if i == 0 else ("support" if i <= 2 else "context")

    attached_sources = {a["source"] for c in candidates for a in c["ablations"]}
    for ab in ablation_entries:
        if ab["source"] not in attached_sources:
            ab["unmatched"] = True

    top = candidates[0] if candidates else None
    decisive = _build_decisive(top) if top else None
    graph = _build_graph(candidates)
    omit = _build_omit(units, top, candidates)
    review = _build_review(top)
    cautions = _global_cautions(candidates, ablation_entries, formula_warnings, top)

    return {
        "version": INNOVATION_SCAN_VERSION,
        "ok": bool(candidates),
        "title": title.strip() or "创新点线索扫描",
        "advisory_only": True,
        "note": ("纯规则线索扫描：只根据表述线索、公式机制与给定消融数值提示可画的候选创新点与需人工核对处；"
                 "不判断新颖性、不替代检索与同行评审。"),
        "stats": {
            "units": len(units),
            "candidates": len(candidates),
            "formulas": len(formula_entries),
            "ablations": len(ablation_entries),
            "evidence_anchors": sum(len(c["evidence_ids"]) for c in candidates),
        },
        "decisive": decisive,
        "candidates": candidates,
        "method_graph": graph,
        "omit": omit,
        "review_focus": review,
        "formulas": formula_entries,
        "ablations": ablation_entries,
        "cautions": cautions,
        "formula_warnings": formula_warnings,
    }


def _top_mechanism(candidate: dict | None) -> str:
    if not candidate:
        return ""
    for label in candidate.get("mechanisms", []):
        if label in ENCODING_BY_MECH:
            return label
    return ""


def _build_decisive(top: dict) -> dict:
    mech = _top_mechanism(top)
    encoding = ENCODING_BY_MECH.get(mech, GENERIC_ENCODING)
    evidence_status = "anchored" if top.get("evidence_ids") else "unverified_claim"
    improved = [a for a in top.get("ablations", []) if a["improved"]]
    return {
        "node_id": "N1",
        "reader_question": f"不看正文时，读者能否从图上回答：{_short(top['sentence'], 46)} 改变了什么、作用在哪个位置？",
        "main_message": top["sentence"],
        "mechanism": mech or "方法改动",
        "operation": {
            "subject": _short(top["sentence"], 80),
            "before": "先画常规做法的输入→输出路径，并标出被改变的位置（具体以原文与公式为准）",
            "operation": _short(top["sentence"], 100),
            "after": "画出改动后的结果状态，保持与 before 同一对象、同一坐标或同一尺度",
            "encoding": encoding,
            "source": top["source"],
            "evidence_status": evidence_status,
            "ablation_support": improved,
        },
        "traces": [{
            "node_id": "N1",
            "subject": _short(top["sentence"], 56),
            "before": "常规路径（需对照原文核实）",
            "operation": mech or "方法改动",
            "after": "改动后的状态（需对照原文核实）",
            "encoding": encoding,
            "source": top["source"],
            "evidence": "reported" if evidence_status == "anchored" else "unverified_claim",
        }],
    }


def _build_graph(candidates: list[dict]) -> dict:
    nodes = []
    edges = []
    for i, c in enumerate(candidates[:5]):
        mech = _top_mechanism(c)
        nodes.append({
            "id": f"N{i + 1}",
            "label": _short(c["sentence"], 30),
            "detail": c["sentence"],
            "source": c["source"],
            "emphasis": c["level"],
            "mechanisms": c["mechanisms"],
            "representation": ENCODING_BY_MECH.get(mech, GENERIC_ENCODING),
            "evidence_ids": c["evidence_ids"],
        })
    for i in range(len(nodes) - 1):
        edges.append({
            "id": f"E{i + 1}",
            "from": nodes[i]["id"],
            "to": nodes[i + 1]["id"],
            "kind": "data",
            "meaning": "按文本顺序连接（规则推断，需对照原文核实依赖方向）",
            "source": "text-order",
        })
    for i, c in enumerate(candidates[:5]):
        if i >= 1 and any("反馈" in m or "迭代" in m or "对抗" in m for m in c["mechanisms"]):
            edges.append({
                "id": f"E{len(edges) + 1}",
                "from": f"N{i + 1}",
                "to": "N1",
                "kind": "feedback",
                "meaning": "文本提到反馈/迭代/对抗线索；返回对象、更新范围与时机需对照原文核验",
                "source": c["source"],
            })
    return {
        "derived_by_rule": True,
        "note": "节点与连线由规则按文本顺序推断，只作画图草稿；科学依赖必须回原文与公式核实。",
        "nodes": nodes,
        "edges": edges,
    }


def _build_omit(units: list[dict], top: dict | None, candidates: list[dict]) -> list[dict]:
    top_sent = top["sentence"] if top else ""
    cand_sents = {c["sentence"] for c in candidates}
    out: list[dict] = []
    seen: set[str] = set()
    for u in units:
        low = u["text"].casefold()
        if u["text"] == top_sent or u["text"] in cand_sents:
            continue
        hits = _match_cues(low, ROUTINE_CUES)
        if not hits:
            continue
        item = _short(u["text"], 52)
        if item in seen:
            continue
        seen.add(item)
        out.append({
            "item": item,
            "reason": f"常规实现/训练细节（命中：{', '.join(hits[:3])}），通常移入图注、备注或正文，避免占用主图面积",
            "source": f"L{u['line']}",
        })
        if len(out) >= 5:
            break
    return out


def _build_review(top: dict | None) -> list[dict]:
    focus = _short(top["sentence"], 28) if top else "核心改动"
    return [
        {"region": "核心机制",
         "question": f"遮住文字说明后，能否仅凭图形指出「{focus}」涉及的算子、操作数与约束？"},
        {"region": "主线",
         "question": "把该候选拿掉后，图是否退化成常规流程？若是，说明它仍停留在背景，需要把改动放回主路径。"},
        {"region": "边界",
         "question": "画面与图注是否区分了示意值与实测值，并写清成立条件（数据、预算或假设）？"},
    ]


def _global_cautions(candidates: list[dict], ablations: list[dict], formula_warnings: list[str],
                     top: dict | None) -> list[str]:
    cautions: list[str] = []
    if top and not top.get("evidence_ids"):
        cautions.append("首选候选未绑定 [E*] 证据锚点：在补上原文证据前，不应对外宣称这是本文贡献。")
    if top and not any(a["improved"] for a in top.get("ablations", [])):
        cautions.append("首选候选没有匹配到可核对的改善数值：不要在图或摘要里写「显著提升」，先补消融/评测证据。")
    unmatched = [a for a in ablations if a.get("unmatched")]
    if unmatched:
        cautions.append("有 {} 条消融记录未匹配到任何候选句子，未参与加权：{}".format(
            len(unmatched), "；".join(f"{a['component']}（{a['metric']}）" for a in unmatched[:3])))
    cautions.extend(formula_warnings)
    for c in candidates:
        if c["kind"] == "formula":
            cautions.append(f"候选 {c['id']} 来自公式结构，正文中没有找到对应句子：需补写动机与效果证据。")
            break
    if not candidates:
        cautions.append("未发现达到阈值的创新线索：请补充方法描述、对照表述或可解析的公式。")
    return cautions


def render_innovation_markdown(report: dict) -> str:
    """把扫描结果渲染为可读的 Markdown 报告。"""
    lines: list[str] = [
        f"# {report.get('title', '创新点线索扫描')}",
        "",
        f"> {report.get('version', INNOVATION_SCAN_VERSION)} · 纯离线规则扫描（advisory only）",
        "",
    ]
    d = report.get("decisive")
    if d:
        lines += [
            "## 一句话主线",
            "",
            f"- **主消息**：{d['main_message']}",
            f"- **读图问题**：{d['reader_question']}",
            f"- **机制类别**：{d['mechanism']}",
            f"- **证据状态**：{d['operation']['evidence_status']}（来源：{d['operation']['source']}）",
            "",
            "### 决定性操作（建议画法）",
            "",
            f"- 改动前（常规路径）：{d['operation']['before']}",
            f"- 改动本身：{d['operation']['operation']}",
            f"- 改动后：{d['operation']['after']}",
            f"- 视觉编码：{d['operation']['encoding']}",
        ]
        improved = d["operation"].get("ablation_support") or []
        if improved:
            lines.append("- 已匹配的改善数值：" + "；".join(
                f"{a['component']} {a['metric']} {a['baseline']} → {a['variant']}（Δ={a['delta']:+g}）"
                for a in improved))
        lines.append("")

    lines += ["## 候选创新点", ""]
    if report.get("candidates"):
        lines += ["| 序号 | 级别 | 分数 | 候选表述 | 线索 | 证据锚点 | 注意 |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for c in report["candidates"]:
            cue_bits = []
            if c["cues"]["novelty"]:
                cue_bits.append("提出/新颖")
            if c["cues"]["contrast"]:
                cue_bits.append("对照")
            if c["mechanisms"]:
                cue_bits.append("机制:" + "/".join(c["mechanisms"][:3]))
            if c["formula_refs"]:
                cue_bits.append("公式:" + ",".join(str(f["index"]) for f in c["formula_refs"]))
            anchors = ",".join(c["evidence_ids"]) or "—"
            note = "；".join(c["cautions"][:2]) or "—"
            lines.append(f"| {c['id']} | {c['level']} | {c['score']} | {c['sentence'].replace('|', '/')} | "
                         f"{' / '.join(cue_bits) or '—'} | {anchors} | {note.replace('|', '/')} |")
    else:
        lines.append("未发现达到阈值的候选线索。")
    lines.append("")

    graph = report.get("method_graph") or {}
    lines += ["## 方法图草稿（规则推断，需原文核实）", ""]
    for n in graph.get("nodes", []):
        lines.append(f"- **{n['id']}**（{n['emphasis']}，{n['source']}）：{n['label']} —— 画法：{n['representation']}")
    if graph.get("edges"):
        lines += ["", "连接："]
        for e in graph["edges"]:
            lines.append(f"- {e['from']} → {e['to']}（{e['kind']}）：{e['meaning']}")
    lines.append("")

    lines += ["## 可移入图注/备注的常规细节", ""]
    if report.get("omit"):
        for o in report["omit"]:
            lines.append(f"- {o['item']}（{o['source']}）：{o['reason']}")
    else:
        lines.append("- 未识别出例行细节（可人工再删减一次）。")
    lines.append("")

    abs_rows = report.get("ablations") or []
    if abs_rows:
        lines += ["## 消融 / 评测证据", "",
                  "| 组件 | 指标 | baseline | variant | Δ | 是否改善 | 备注 |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for a in abs_rows:
            rel = f"{a['relative_percent']:+.2f}%" if a.get("relative_percent") is not None else "—"
            note = "未匹配到候选句子" if a.get("unmatched") else "已匹配"
            lines.append(f"| {a['component']} | {a['metric']} | {a['baseline']:g} | {a['variant']:g} | "
                         f"{a['delta']:+g}（{rel}） | {'是' if a['improved'] else '否'} | {note} |")
        lines.append("")

    lines += ["## 成品图复核问题", ""]
    for r in report.get("review_focus", []):
        lines.append(f"- **{r['region']}**：{r['question']}")
    lines.append("")

    lines += ["## 诚实边界", "", report.get("note", "")]
    for c in report.get("cautions", []):
        lines.append(f"- {c}")
    lines.append("")
    return "\n".join(lines)


def export_innovation_scan(
    method_text: str,
    *,
    formulas: list[str] | None = None,
    ablations: list[dict] | None = None,
    evidence_blocks: list[Any] | None = None,
    title: str = "",
) -> dict:
    report = scan_method_innovation(
        method_text, formulas=formulas, ablations=ablations,
        evidence_blocks=evidence_blocks, title=title,
    )
    report["report_md"] = render_innovation_markdown(report)
    return report
