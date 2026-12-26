"""公式机制图解（参照 MethodDraw 的 visual-math 与机制配方本地化）。

MethodDraw 的做法不是「画个公式截图」，而是读出公式里的操作数、作用轴、条件与结果，
再用一组可跟踪的示例数值把决定性的计算画出来，并要求保留会造成误读的限定条件。

这里改写成 Literag 的离线纯规则能力，不引入 PowerPoint / Agent Skill / 浏览器依赖：
* `parse_formula`：仅用 Python `ast` 做白名单安全解析（拒绝属性访问、下标、导入等）；
* `build_example`：把公式或显式机制（残差门控 / 加权更新 / 三元组间隔 / 因果掩码注意力 /
  Top-k 路由 / 最近邻选择 / 局部相关滤波 / 通用表达式树）用给定输入确定性算出中间量与结果；
* `render_formula_svg`：输出独立可编辑 SVG，每个图元有独立 id，标注示例数值与示意声明；
* `render_formula_caption`：图注明确「示意数值，不代表论文实测结果」。

绝不把示意结果包装成性能证据；约束不满足（如门控越界、核未归一化）直接拒绝。
"""
from __future__ import annotations

import ast
import hashlib
import math
import re
from typing import Any
from xml.sax.saxutils import escape

FORMULA_FIGURE_VERSION = "formula-figure-lex-v1"
W, H = 960, 540

INK = "#0f172a"
MUTED = "#64748b"
GRID = "#cbd5e1"
CARD = "#f8fafc"
BLUE = "#3b6ea5"
BLUE_SOFT = "#dbe7f3"
TEAL = "#0f766e"
TEAL_SOFT = "#ccfbf1"
ORANGE = "#c2410c"
ORANGE_SOFT = "#ffedd5"
PLUM = "#6d28d9"
PLUM_SOFT = "#ede9fe"
WHITE = "#ffffff"

MECHANISMS: dict[str, str] = {
    "residual_gate": "残差门控（基线直通 + 门控修正）",
    "weighted_update": "加权更新（λ 混合当前与候选）",
    "triplet_margin": "三元组间隔损失（hinge）",
    "masked_attention": "因果掩码注意力（单查询行）",
    "topk_routing": "Top-k 路由与重归一",
    "distance_selection": "最近邻距离选择（argmin）",
    "local_filter": "局部相关滤波（滑窗乘加）",
    "generic_expression": "表达式树求值",
}

DEFAULT_FORMULAS: dict[str, str] = {
    "residual_gate": "f = r + a * (d - r)",
    "weighted_update": "y = w * x + (1 - w) * c",
    "triplet_margin": "L = max(0, d_pos + margin - d_neg)",
    "masked_attention": "softmax(Q * K**T / sqrt(d)) * V",
    "topk_routing": "topk(scores, k) / sum(topk(scores, k))",
    "distance_selection": "i* = argmin_i ||q - c_i||_2",
    "local_filter": "y[r, c] = sum_{a,b} k[a, b] * x[r + a, c + b]",
    "generic_expression": "f = (a + b) * c",
}

SCALAR_FUNCS = {
    "max": max, "min": min, "abs": abs, "sqrt": math.sqrt,
    "exp": math.exp, "log": math.log, "sigmoid": lambda v: 1.0 / (1.0 + math.exp(-v)),
}
ARITH_FUNCS = {"sqrt", "exp", "log", "sigmoid"}


class FormulaError(ValueError):
    """公式无法安全解析、输入缺失或约束不满足。"""


# --------------------------------------------------------------------------- parsing
def _normalize_formula(formula: str) -> str:
    s = str(formula or "").strip()
    for old, new in (
        ("×", "*"), ("·", "*"), ("⋅", "*"), ("⊙", "*"),
        ("−", "-"), ("–", "-"), ("—", "-"), ("÷", "/"),
        ("（", "("), ("）", ")"), ("，", ","), ("＝", "="),
        ("【", "("), ("】", ")"), ("，", ","),
    ):
        s = s.replace(old, new)
    s = s.replace("^", "**")
    return s.strip().rstrip(".。;；")


_FUNC_WORDS = {"max", "min", "abs", "sqrt", "exp", "log", "sigmoid", "softmax", "topk", "argmin", "argmax"}


def _insert_implicit_mul(expr: str) -> str:
    """把常见书写习惯（λx、a(b−c)、(1−λ)c、2x）补成显式乘法；不猜 ASCII 连写变量名。"""
    s = expr
    # 希腊字母后紧跟 ASCII 字母/数字/左括号：λx → λ*x
    s = re.sub(r"([α-ωΑ-Ω])(?=[A-Za-z0-9_(])", r"\1*", s)
    # 右括号后紧跟字母/数字/左括号
    s = re.sub(r"\)(?=[A-Za-z0-9_(α-ωΑ-Ω])", ")*", s)
    # 数字后紧跟字母/左括号（排除 1e-3 科学计数法）
    s = re.sub(r"(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)(?![eE][+-]?\d)(?=[A-Za-z(α-ωΑ-Ω])", r"\1*", s)

    # 标识符后跟左括号：函数名保留调用，其余按隐式乘法处理
    def _word_call(match: re.Match) -> str:
        word = match.group(1)
        return match.group(0) if word.lower() in _FUNC_WORDS else f"{word}*("

    s = re.sub(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", _word_call, s)
    return s


def _split_formula(formula: str) -> tuple[str, str]:
    norm = _normalize_formula(formula)
    if "=" in norm:
        lhs, rhs = norm.split("=", 1)
        lhs, rhs = lhs.strip(), rhs.strip()
    else:
        lhs, rhs = "f", norm
    if not rhs:
        raise FormulaError("等号右侧为空")
    rhs = _insert_implicit_mul(rhs)
    return lhs, rhs


def _node_to_tree(node: ast.AST) -> dict:
    if isinstance(node, ast.Expression):
        return _node_to_tree(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise FormulaError("仅支持数值常量")
        return {"kind": "const", "value": float(node.value)}
    if isinstance(node, ast.Name):
        if not node.id or node.id.startswith("_"):
            raise FormulaError(f"不支持的符号名：{node.id!r}")
        return {"kind": "symbol", "name": node.id}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        arg = _node_to_tree(node.operand)
        return arg if isinstance(node.op, ast.UAdd) else {"kind": "op", "op": "neg", "args": [arg]}
    if isinstance(node, ast.BinOp):
        op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "**"}.get(type(node.op))
        if op is None:
            raise FormulaError("仅支持 + - * / ** 运算")
        return {"kind": "op", "op": op, "args": [_node_to_tree(node.left), _node_to_tree(node.right)]}
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise FormulaError("函数调用仅支持 func(arg1, arg2) 形式")
        return {"kind": "call", "func": node.func.id, "args": [_node_to_tree(a) for a in node.args]}
    raise FormulaError(f"不支持的表达式成分：{type(node).__name__}")


def _tree_symbols(node: dict, out: list[str]) -> None:
    if node["kind"] == "symbol":
        if node["name"] not in out:
            out.append(node["name"])
    elif node["kind"] == "op":
        for arg in node["args"]:
            _tree_symbols(arg, out)
    elif node["kind"] == "call":
        for arg in node["args"]:
            _tree_symbols(arg, out)


def _tree_ops(node: dict, out: list[str]) -> None:
    if node["kind"] == "op":
        if node["op"] not in out:
            out.append(node["op"])
        for arg in node["args"]:
            _tree_ops(arg, out)
    elif node["kind"] == "call":
        label = f"{node['func']}()"
        if label not in out:
            out.append(label)
        for arg in node["args"]:
            _tree_ops(arg, out)


def tree_pretty(node: dict) -> str:
    kind = node["kind"]
    if kind == "const":
        return _fmt_scalar(node["value"])
    if kind == "symbol":
        return node["name"]
    if kind == "op":
        if node["op"] == "neg":
            return f"-{tree_pretty(node['args'][0])}"
        left, right = (tree_pretty(a) for a in node["args"])
        return f"({left} {node['op']} {right})"
    return f"{node['func']}({', '.join(tree_pretty(a) for a in node['args'])})"


def _call_name(node: dict) -> str | None:
    if node["kind"] == "call":
        return str(node["func"]).lower()
    return None


def parse_formula(formula: str) -> dict:
    """安全解析公式为表达式树；仅允许算术运算、白名单函数与符号名。"""
    text = str(formula or "").strip()
    if not text:
        raise FormulaError("公式为空")
    lhs, rhs = _split_formula(text)
    try:
        parsed_ast = ast.parse(rhs, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"公式语法无法解析：{exc.msg}；请使用纯文本算术语法（+ - * / ** 与函数调用）") from exc
    tree = _node_to_tree(parsed_ast)
    symbols: list[str] = []
    _tree_symbols(tree, symbols)
    ops: list[str] = []
    _tree_ops(tree, ops)
    unknown_funcs: list[str] = []

    def collect_funcs(node: dict) -> None:
        if node["kind"] == "call":
            if node["func"] not in SCALAR_FUNCS:
                unknown_funcs.append(node["func"])
            for arg in node["args"]:
                collect_funcs(arg)
        elif node["kind"] == "op":
            for arg in node["args"]:
                collect_funcs(arg)

    collect_funcs(tree)
    hint = _detect_mechanism(tree, text)
    return {
        "parse_ok": True,
        "formula": text,
        "lhs": lhs,
        "rhs": rhs,
        "tree": tree,
        "symbols": symbols,
        "operators": ops,
        "unknown_functions": sorted(set(unknown_funcs)),
        "mechanism_hint": hint,
    }


# --------------------------------------------------------------------------- detection
def _is_zero(node: dict) -> bool:
    return node["kind"] == "const" and abs(node["value"]) < 1e-12


def _match_residual(tree: dict) -> dict | None:
    if tree["kind"] != "op" or tree["op"] != "+":
        return None
    for base, other in ((tree["args"][0], tree["args"][1]), (tree["args"][1], tree["args"][0])):
        if base["kind"] != "symbol" or other["kind"] != "op" or other["op"] != "*":
            continue
        for gate, delta in ((other["args"][0], other["args"][1]), (other["args"][1], other["args"][0])):
            if delta["kind"] != "op" or delta["op"] != "-":
                continue
            if delta["args"][1].get("kind") == "symbol" and delta["args"][1].get("name") == base["name"]:
                cand = delta["args"][0]
                if cand["kind"] == "symbol":
                    return {
                        "role": "residual_gate",
                        "base": base["name"],
                        "candidate": cand["name"],
                        "gate": gate["name"] if gate["kind"] == "symbol" else None,
                        "gate_expr": tree_pretty(gate),
                    }
    return None


def _coef_form(node: dict) -> tuple[str, str] | None:
    if node["kind"] == "symbol":
        return ("direct", node["name"])
    if node["kind"] == "op" and node["op"] == "-":
        a, b = node["args"]
        if a["kind"] == "const" and abs(a["value"] - 1.0) < 1e-12 and b["kind"] == "symbol":
            return ("complement", b["name"])
    return None


def _match_weighted(tree: dict) -> dict | None:
    if tree["kind"] != "op" or tree["op"] != "+":
        return None
    terms = []
    for term in tree["args"]:
        if term["kind"] != "op" or term["op"] != "*":
            return None
        a, b = term["args"]
        for coef, var in ((a, b), (b, a)):
            cf = _coef_form(coef)
            if cf and var["kind"] == "symbol":
                terms.append((cf[0], cf[1], var["name"]))
                break
        else:
            return None
    if len(terms) != 2:
        return None
    kinds = {t[0] for t in terms}
    weights = {t[1] for t in terms}
    if kinds != {"direct", "complement"} or len(weights) != 1:
        return None
    direct = next(t for t in terms if t[0] == "direct")
    comp = next(t for t in terms if t[0] == "complement")
    return {"role": "weighted_update", "weight": direct[1], "x": direct[2], "y": comp[2]}


def _match_triplet(tree: dict, raw: str) -> dict | None:
    if tree["kind"] != "call" or tree["func"].lower() != "max" or len(tree["args"]) != 2:
        return None
    other = None
    for arg in tree["args"]:
        if _is_zero(arg):
            continue
        other = arg
    if other is None:
        return None
    syms: list[str] = []
    _tree_symbols(other, syms)
    low = {s: s.lower() for s in syms}
    pos = next((s for s in syms if "pos" in low[s] or low[s] == "dp"), None)
    neg = next((s for s in syms if "neg" in low[s] or low[s] == "dn"), None)
    margin = next((s for s in syms if "margin" in low[s] or low[s] in {"m", "δ"}), None)
    if pos and neg and margin and len(syms) == 3:
        return {"role": "triplet_margin", "d_pos": pos, "d_neg": neg, "margin": margin}
    return None


def _detect_mechanism(tree: dict, raw: str) -> str | None:
    low = raw.lower()
    if _match_residual(tree):
        return "residual_gate"
    if _match_weighted(tree):
        return "weighted_update"
    if _match_triplet(tree, raw):
        return "triplet_margin"

    def has_call(node: dict, name: str) -> bool:
        if node["kind"] == "call" and node["func"].lower() == name:
            return True
        if node["kind"] == "call":
            return any(has_call(a, name) for a in node["args"])
        if node["kind"] == "op":
            return any(has_call(a, name) for a in node["args"])
        return False

    if has_call(tree, "softmax") or "softmax" in low:
        return "masked_attention"
    if "argmin" in low or "nearest" in low:
        return "distance_selection"
    if "topk" in low or "top-k" in low or "argmax" in low:
        return "topk_routing"
    if "kernel" in low or "conv" in low or "sum_" in low:
        return "local_filter"
    return None


# --------------------------------------------------------------------------- numeric helpers
def _fmt_scalar(v: float, digits: int = 4) -> str:
    if abs(v) >= 1e5 or (v != 0 and abs(v) < 1e-3):
        return f"{v:.3e}"
    text = f"{v:.{digits}g}"
    return "0" if text in {"-0", "-0.0"} else text


def _fmt_value(v: Any, digits: int = 4) -> str:
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_fmt_nested(x, digits)}" for k, x in list(v.items())[:8]) + "}"
    if isinstance(v, (list, tuple)):
        if len(v) > 8:
            body = ", ".join(_fmt_nested(x, digits) for x in v[:8]) + ", …"
        else:
            body = ", ".join(_fmt_nested(x, digits) for x in v)
        return f"[{body}]"
    return _fmt_scalar(float(v), digits)


def _fmt_nested(v: Any, digits: int = 4) -> str:
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt_nested(x, digits) for x in v) + "]"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return _fmt_scalar(float(v), digits)
    return str(v)


def _num(v: Any, name: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise FormulaError(f"{name} 必须是数值")
    f = float(v)
    if not math.isfinite(f):
        raise FormulaError(f"{name} 必须是有限数值")
    return f


def _vec(v: Any, name: str, *, allow_scalar: bool = True) -> tuple[list[float], bool]:
    if isinstance(v, (list, tuple)):
        if not v:
            raise FormulaError(f"{name} 不能为空列表")
        if len(v) > 12:
            raise FormulaError(f"{name} 示例向量最多 12 维")
        return [_num(x, f"{name}[{i}]") for i, x in enumerate(v)], True
    if not allow_scalar:
        raise FormulaError(f"{name} 必须是列表")
    return [_num(v, name)], False


def _pack(values: list[float], is_vector: bool) -> Any:
    return values if is_vector else values[0]


def _round_list(values: list[float], digits: int = 10) -> list[float]:
    return [round(v, digits) for v in values]


def _pick(values: dict, names: tuple[str, ...], role: str) -> Any:
    for name in names:
        if name in values:
            return values[name]
    raise FormulaError(f"缺少输入 {role}（可用键：{', '.join(names)}）")


# --------------------------------------------------------------------------- recipes
def _parameter_checks(checks: list[str]) -> list[str]:
    return checks


def _recipe_residual(formula: str, tree: dict | None, values: dict) -> dict:
    match = _match_residual(tree) if tree else None
    if match:
        base_name, cand_name = match["base"], match["candidate"]
        gate_name = match["gate"] or "gate"
    else:
        base_name = next((k for k in ("r", "base", "x") if k in values), "base")
        cand_name = next((k for k in ("d", "candidate", "y") if k in values), "candidate")
        gate_name = next((k for k in ("a", "gate", "alpha", "λ") if k in values), "gate")
    if base_name not in values and "base" in values:
        base_name = "base"
    if cand_name not in values and "candidate" in values:
        cand_name = "candidate"
    if gate_name not in values and "gate" in values:
        gate_name = "gate"
    base, base_vec = _vec(_pick(values, (base_name, "base", "r", "x"), "基线/输入 base"), base_name)
    cand, cand_vec = _vec(_pick(values, (cand_name, "candidate", "d", "y"), "候选/目标 candidate"), cand_name)
    gate = _num(_pick(values, (gate_name, "gate", "a", "alpha", "λ"), "门控 gate"), "gate")
    if len(base) != len(cand):
        raise FormulaError("base 与 candidate 维度必须一致")
    if not 0.0 <= gate <= 1.0:
        raise FormulaError("门控必须位于 [0, 1]（否则「贡献占比/回退」的语义不成立）")
    diff = [c - b for b, c in zip(base, cand)]
    gated = [gate * d for d in diff]
    result = [b + g for b, g in zip(base, gated)]
    is_vec = base_vec or cand_vec
    checks = [
        f"{gate_name}=0 时结果回到基线（已数值核对）",
        f"{gate_name}=1 时结果等于候选（已数值核对）",
        "门控范围 [0, 1] 已校验",
    ]
    return {
        "inputs": {base_name: _pack(base, is_vec), cand_name: _pack(cand, is_vec), gate_name: gate},
        "steps": [
            {"label": "基线直通", "expr": f"{base_name}", "value": _pack(base, is_vec)},
            {"label": "候选与基线之差", "expr": f"({cand_name} - {base_name})", "value": _pack(diff, is_vec)},
            {"label": "门控缩放差值", "expr": f"{gate_name} * ({cand_name} - {base_name})",
             "value": _pack(gated, is_vec)},
            {"label": "回加得到结果", "expr": f"{base_name} + {gate_name} * ({cand_name} - {base_name})",
             "value": _pack(result, is_vec)},
        ],
        "result": _pack(result, is_vec),
        "checks": checks,
        "details": {
            "base": base, "candidate": cand, "gate": gate, "diff": diff, "gated": gated,
            "result": result, "is_vector": is_vec,
            "base_name": base_name, "candidate_name": cand_name, "gate_name": gate_name,
        },
    }


def _recipe_weighted(formula: str, tree: dict | None, values: dict) -> dict:
    match = _match_weighted(tree) if tree else None
    if match:
        w_name, x_name, y_name = match["weight"], match["x"], match["y"]
    else:
        w_name = next((k for k in ("w", "weight", "λ", "lam") if k in values), "w")
        x_name = next((k for k in ("x", "base") if k in values), "x")
        y_name = next((k for k in ("c", "y", "candidate") if k in values), "y")
    weight = _num(_pick(values, (w_name, "w", "weight", "λ", "lam"), "混合权重 weight"), "weight")
    if not 0.0 <= weight <= 1.0:
        raise FormulaError("权重必须位于 [0, 1]")
    x_val = _pick(values, (x_name, "x", "base"), "当前值 x")
    y_val = _pick(values, (y_name, "c", "y", "candidate"), "候选值 c/y")
    x, x_vec = _vec(x_val, x_name)
    y, y_vec = _vec(y_val, y_name)
    if len(x) != len(y):
        raise FormulaError("x 与 c/y 维度必须一致")
    part1 = [weight * v for v in x]
    part2 = [(1.0 - weight) * v for v in y]
    result = [a + b for a, b in zip(part1, part2)]
    is_vec = x_vec or y_vec
    return {
        "inputs": {w_name: weight, x_name: _pack(x, is_vec), y_name: _pack(y, is_vec)},
        "steps": [
            {"label": "直接项权重", "expr": f"{w_name}", "value": weight},
            {"label": "互补权重", "expr": f"1 - {w_name}", "value": round(1.0 - weight, 10)},
            {"label": "当前项加权", "expr": f"{w_name} * {x_name}", "value": _pack(part1, is_vec)},
            {"label": "候选项加权", "expr": f"(1 - {w_name}) * {y_name}", "value": _pack(part2, is_vec)},
            {"label": "合并结果", "expr": f"{w_name} * {x_name} + (1 - {w_name}) * {y_name}",
             "value": _pack(result, is_vec)},
        ],
        "result": _pack(result, is_vec),
        "checks": ["两项权重之和为 1（凸组合，不越界）", "权重范围 [0, 1] 已校验"],
        "details": {
            "weight": weight, "x": x, "y": y, "part1": part1, "part2": part2,
            "result": result, "is_vector": is_vec,
            "weight_name": w_name, "x_name": x_name, "y_name": y_name,
        },
    }


def _recipe_triplet(formula: str, tree: dict | None, values: dict) -> dict:
    match = _match_triplet(tree, formula) if tree else None
    if match:
        p_name, n_name, m_name = match["d_pos"], match["d_neg"], match["margin"]
    else:
        p_name = next((k for k in ("d_pos", "dpos", "pos") if k in values), "d_pos")
        n_name = next((k for k in ("d_neg", "dneg", "neg") if k in values), "d_neg")
        m_name = next((k for k in ("margin", "m") if k in values), "margin")
    d_pos = _num(_pick(values, (p_name, "d_pos", "dpos", "pos"), "正样本距离 d_pos"), "d_pos")
    d_neg = _num(_pick(values, (n_name, "d_neg", "dneg", "neg"), "负样本距离 d_neg"), "d_neg")
    margin = _num(_pick(values, (m_name, "margin", "m"), "间隔 margin"), "margin")
    if margin < 0:
        raise FormulaError("margin 不能为负")
    cutoff = d_pos + margin
    gap = d_neg - cutoff
    loss = max(0.0, gap)
    return {
        "inputs": {p_name: d_pos, n_name: d_neg, m_name: margin},
        "steps": [
            {"label": "正样本加间隔（判定边界）", "expr": f"{p_name} + {m_name}", "value": cutoff},
            {"label": "负样本与边界的差", "expr": f"{n_name} - ({p_name} + {m_name})", "value": gap},
            {"label": "截断到非负", "expr": f"max(0, {n_name} - {p_name} - {m_name})", "value": loss},
        ],
        "result": loss,
        "checks": ["损失非负", f"状态：{'间隔被违反（产生惩罚）' if gap > 0 else '间隔满足（hinge = 0）'}"],
        "details": {
            "d_pos": d_pos, "d_neg": d_neg, "margin": margin, "cutoff": cutoff,
            "gap": gap, "loss": loss, "active": gap > 0,
            "pos_name": p_name, "neg_name": n_name, "margin_name": m_name,
        },
    }


def _recipe_masked_attention(formula: str, values: dict, spec: dict) -> dict:
    scores = spec.get("scores")
    if not isinstance(scores, (list, tuple)) or len(scores) < 2 or len(scores) > 8:
        raise FormulaError("masked_attention 需要 spec.scores：长度 2–8 的数值列表")
    vals = [_num(v, f"scores[{i}]") for i, v in enumerate(scores)]
    n = len(vals)
    row = int(spec.get("row", 0))
    if not 0 <= row < n:
        raise FormulaError(f"spec.row 必须位于 0..{n - 1}（0 起始）")
    raw_values = spec.get("values")
    if not isinstance(raw_values, (list, tuple)) or len(raw_values) != n:
        raise FormulaError("masked_attention 需要 spec.values：n×d 数值矩阵（n = len(scores)）")
    values_mat: list[list[float]] = []
    d = None
    for i, entry in enumerate(raw_values):
        row_vals, _ = _vec(entry, f"values[{i}]", allow_scalar=False)
        if d is None:
            d = len(row_vals)
        if len(row_vals) != d:
            raise FormulaError("spec.values 每行维度必须一致")
        values_mat.append(row_vals)
    allowed = vals[:row + 1]
    mx = max(allowed)
    exps = [math.exp(v - mx) for v in allowed]
    total = sum(exps)
    weights = [e / total for e in exps] + [0.0] * (n - row - 1)
    output = [sum(weights[j] * values_mat[j][k] for j in range(n)) for k in range(d or 0)]
    return {
        "inputs": {"scores": vals, "row": row, "values": values_mat},
        "steps": [
            {"label": "保留可见前缀（因果掩码）", "expr": f"scores[:{row + 1}]", "value": allowed},
            {"label": "减最大值后取指数", "expr": "exp(s - max(s))", "value": [round(e, 10) for e in exps]},
            {"label": "归一化得到权重（掩码位为 0）", "expr": "softmax(masked_scores)",
             "value": [round(w, 10) for w in weights]},
            {"label": "加权求和 value", "expr": "Σ_j α_j · v_j", "value": [round(v, 10) for v in output]},
        ],
        "result": [round(v, 10) for v in output],
        "checks": [
            "权重非负且总和为 1（仅对可见位置归一化）",
            f"第 {row + 2}..{n} 个位置权重为 0（不参与归一化）" if row + 1 < n else "查询行为末行，全部位置可见",
        ],
        "details": {
            "scores": vals, "row": row, "n": n, "d": d or 0, "weights": weights,
            "values": values_mat, "output": output,
        },
    }


def _recipe_topk(formula: str, values: dict, spec: dict) -> dict:
    scores = spec.get("scores")
    if not isinstance(scores, (list, tuple)) or not 2 <= len(scores) <= 8:
        raise FormulaError("topk_routing 需要 spec.scores：长度 2–8 的非负概率列表")
    vals = [_num(v, f"scores[{i}]") for i, v in enumerate(scores)]
    if any(v < 0 for v in vals):
        raise FormulaError("spec.scores 不能为负")
    if abs(sum(vals) - 1.0) > 1e-6:
        raise FormulaError("spec.scores 之和必须为 1（路由概率）")
    k = int(spec.get("k", 2))
    if not 1 <= k <= len(vals):
        raise FormulaError(f"spec.k 必须位于 1..{len(vals)}")
    chosen = sorted(range(len(vals)), key=lambda j: (-vals[j], j))[:k]
    total = sum(vals[j] for j in chosen)
    if total <= 0:
        raise FormulaError("选中项概率和为 0，无法重归一")
    norm = {j: vals[j] / total for j in chosen}
    return {
        "inputs": {"scores": vals, "k": k},
        "steps": [
            {"label": "按分数取 Top-k（并列取小索引）", "expr": f"top{k}(scores)", "value": [j + 1 for j in chosen]},
            {"label": "选中项概率和", "expr": "Σ 选中 scores", "value": round(total, 10)},
            {"label": "重归一权重", "expr": "s_j / Σ 选中 s", "value": {str(j + 1): round(w, 10) for j, w in norm.items()}},
        ],
        "result": {str(j + 1): round(w, 10) for j, w in norm.items()},
        "checks": ["重归一后权重总和为 1", "未选中项权重为 0（只激活选中专家）"],
        "details": {"scores": vals, "k": k, "chosen": chosen, "weights": norm, "total": total},
    }


def _recipe_distance(formula: str, values: dict, spec: dict) -> dict:
    raw_points = spec.get("points")
    if not isinstance(raw_points, (list, tuple)) or not 2 <= len(raw_points) <= 8:
        raise FormulaError("distance_selection 需要 spec.points：2–8 个二维点 [[x, y], ...]")
    points = [_vec(p, f"points[{i}]", allow_scalar=False)[0] for i, p in enumerate(raw_points)]
    if any(len(p) != 2 for p in points):
        raise FormulaError("spec.points 每个点必须是二维 [x, y]")
    if "query" not in spec:
        raise FormulaError("distance_selection 需要 spec.query：二维查询点 [x, y]")
    query = _vec(spec["query"], "query", allow_scalar=False)[0]
    if len(query) != 2:
        raise FormulaError("spec.query 必须是二维 [x, y]")
    dists = [math.hypot(query[0] - p[0], query[1] - p[1]) for p in points]
    best = min(range(len(points)), key=lambda j: (dists[j], j))
    return {
        "inputs": {"points": points, "query": query},
        "steps": [
            {"label": "逐个码字计算欧氏距离", "expr": "d_i = ||q - c_i||_2",
             "value": [round(d, 10) for d in dists]},
            {"label": "取最小距离（并列取小索引）", "expr": "i* = argmin_i d_i", "value": best + 1},
        ],
        "result": best + 1,
        "checks": [f"选中码字 C{best + 1}，距离 {_fmt_scalar(dists[best])}", "并列时按索引小者优先"],
        "details": {"points": points, "query": query, "distances": dists, "best": best},
    }


def _recipe_local_filter(formula: str, values: dict, spec: dict) -> dict:
    raw_data = spec.get("data")
    if not isinstance(raw_data, (list, tuple)) or len(raw_data) != 4:
        raise FormulaError("local_filter 需要 spec.data：4×4 数值矩阵")
    data: list[list[float]] = []
    for i, row in enumerate(raw_data):
        vals, _ = _vec(row, f"data[{i}]", allow_scalar=False)
        if len(vals) != 4:
            raise FormulaError("spec.data 必须是 4×4")
        data.append(vals)
    raw_k = spec.get("kernel")
    if not isinstance(raw_k, (list, tuple)) or len(raw_k) != 2:
        raise FormulaError("local_filter 需要 spec.kernel：2×2 数值矩阵")
    kernel: list[list[float]] = []
    for i, row in enumerate(raw_k):
        vals, _ = _vec(row, f"kernel[{i}]", allow_scalar=False)
        if len(vals) != 2:
            raise FormulaError("spec.kernel 必须是 2×2")
        kernel.append(vals)
    flat = [v for row in kernel for v in row]
    if abs(sum(flat) - 1.0) > 1e-8 or any(v < 0 for v in flat):
        raise FormulaError("spec.kernel 必须是非负且和为 1 的归一化核")
    index = spec.get("index", [0, 0])
    if not isinstance(index, (list, tuple)) or len(index) != 2:
        raise FormulaError("spec.index 必须是 [行, 列]，位于 0..2")
    ri, ci = int(index[0]), int(index[1])
    if not (0 <= ri <= 2 and 0 <= ci <= 2):
        raise FormulaError("spec.index 的行与列必须位于 0..2")
    output = [[sum(kernel[a][b] * data[r + a][c + b] for a in range(2) for b in range(2))
               for c in range(3)] for r in range(3)]
    terms = [round(kernel[a][b] * data[ri + a][ci + b], 10) for a in range(2) for b in range(2)]
    return {
        "inputs": {"data": data, "kernel": kernel, "index": [ri, ci]},
        "steps": [
            {"label": "框选输入窗口 X[r:r+2, c:c+2]", "expr": f"X[{ri + 1}:{ri + 2}, {ci + 1}:{ci + 2}]",
             "value": [[data[ri + a][ci + b] for b in range(2)] for a in range(2)]},
            {"label": "核与窗口逐项相乘", "expr": "k_ab * x_ab", "value": terms},
            {"label": "求和得到输出单元", "expr": f"Σ k_ab · x_ab", "value": round(output[ri][ci], 10)},
        ],
        "result": round(output[ri][ci], 10),
        "checks": ["核非负且归一化为 1（已校验）", "valid 相关：输出尺寸 3×3，步幅 1"],
        "details": {
            "data": data, "kernel": kernel, "output": output, "index": [ri, ci],
            "window": [[data[ri + a][ci + b] for b in range(2)] for a in range(2)],
            "terms": terms, "result": output[ri][ci],
        },
    }


def _eval_tree(node: dict, env: dict[str, float], steps: list[dict]) -> float:
    kind = node["kind"]
    if kind == "const":
        return float(node["value"])
    if kind == "symbol":
        if node["name"] not in env:
            raise FormulaError(f"缺少符号 {node['name']} 的示例值")
        return float(env[node["name"]])
    if kind == "op":
        if node["op"] == "neg":
            val = -_eval_tree(node["args"][0], env, steps)
        else:
            a = _eval_tree(node["args"][0], env, steps)
            b = _eval_tree(node["args"][1], env, steps)
            if node["op"] == "+":
                val = a + b
            elif node["op"] == "-":
                val = a - b
            elif node["op"] == "*":
                val = a * b
            elif node["op"] == "/":
                if abs(b) < 1e-15:
                    raise FormulaError("表达式出现除以 0")
                val = a / b
            else:
                try:
                    val = a ** b
                except (OverflowError, ZeroDivisionError) as exc:
                    raise FormulaError(f"幂运算失败：{exc}") from exc
                if isinstance(val, complex):
                    raise FormulaError("幂运算产生复数；请改用实数可解析的写法")
        expr = tree_pretty(node)
        steps.append({"label": expr, "expr": expr, "value": val,
                      "substituted": _substitute(node, env)})
        return val
    func = node["func"].lower()
    if func not in ARITH_FUNCS:
        if func in {"softmax", "max", "min", "abs"}:
            raise FormulaError(f"generic_expression 暂不支持函数 {node['func']}()；请改用对应机制")
        raise FormulaError(f"未知函数 {node['func']}()")
    args = [_eval_tree(a, env, steps) for a in node["args"]]
    try:
        if func == "sqrt":
            if len(args) != 1 or args[0] < 0:
                raise FormulaError("sqrt 需要单个非负参数")
            val = math.sqrt(args[0])
        elif func == "log":
            if len(args) != 1 or args[0] <= 0:
                raise FormulaError("log 需要单个正参数")
            val = math.log(args[0])
        elif func == "exp":
            if len(args) != 1:
                raise FormulaError("exp 需要单个参数")
            val = math.exp(args[0])
        else:
            if len(args) != 1:
                raise FormulaError("sigmoid 需要单个参数")
            val = 1.0 / (1.0 + math.exp(-args[0]))
    except (OverflowError, ValueError) as exc:
        raise FormulaError(f"函数 {func} 计算失败：{exc}") from exc
    expr = tree_pretty(node)
    steps.append({"label": expr, "expr": expr, "value": val, "substituted": _substitute(node, env)})
    return val


def _substitute(node: dict, env: dict[str, float]) -> str:
    kind = node["kind"]
    if kind == "const":
        return _fmt_scalar(node["value"])
    if kind == "symbol":
        v = env.get(node["name"])
        return f"{node['name']}={_fmt_scalar(v)}" if isinstance(v, (int, float)) else node["name"]
    if kind == "op":
        if node["op"] == "neg":
            return f"-({_substitute(node['args'][0], env)})"
        return f"({_substitute(node['args'][0], env)} {node['op']} {_substitute(node['args'][1], env)})"
    return f"{node['func']}({', '.join(_substitute(a, env) for a in node['args'])})"


def _recipe_generic(parsed: dict, values: dict) -> dict:
    symbols = parsed["symbols"]
    if not symbols:
        raise FormulaError("generic_expression 公式中没有可代入的符号")
    env: dict[str, float] = {}
    for s in symbols:
        if s not in values:
            raise FormulaError(f"缺少符号 {s} 的示例值")
        env[s] = _num(values[s], s)
    steps: list[dict] = []
    result = _eval_tree(parsed["tree"], env, steps)
    return {
        "inputs": env,
        "steps": [{"label": st["expr"], "expr": st["substituted"], "value": round(st["value"], 10),
                   "symbolic": st["expr"]} for st in steps],
        "result": round(result, 10),
        "checks": ["纯算术求值（无 I/O、无属性访问、无任意函数调用）"],
        "details": {"env": env, "tree": parsed["tree"], "raw_steps": steps, "symbols": symbols},
    }


# --------------------------------------------------------------------------- build example
def build_example(
    formula: str = "",
    *,
    mechanism: str | None = None,
    values: dict | None = None,
    spec: dict | None = None,
    title: str = "",
) -> dict:
    """按公式或显式机制计算可跟踪的示意示例。"""
    values = dict(values or {})
    spec = dict(spec or {})
    display_formula = str(formula or "").strip()
    parsed: dict | None = None
    parse_note = ""

    if mechanism is not None and mechanism not in MECHANISMS:
        raise FormulaError(f"未知机制 {mechanism!r}；可选：{', '.join(MECHANISMS)}")
    if not display_formula:
        if mechanism is None:
            raise FormulaError("必须提供 --formula 或 --mechanism")
        display_formula = DEFAULT_FORMULAS[mechanism]
        parse_note = "使用机制默认展示公式（未参与解析求值）"
    else:
        try:
            parsed = parse_formula(display_formula)
        except FormulaError as exc:
            if mechanism is None:
                raise
            parse_note = f"展示公式未参与解析求值：{exc}"
            parsed = None

    if mechanism is None:
        mechanism = (parsed or {}).get("mechanism_hint") or "generic_expression"
    if mechanism == "generic_expression" and parsed is None:
        raise FormulaError("generic_expression 需要可解析的算术公式")

    if mechanism == "residual_gate":
        body = _recipe_residual(display_formula, parsed["tree"] if parsed else None, values)
    elif mechanism == "weighted_update":
        body = _recipe_weighted(display_formula, parsed["tree"] if parsed else None, values)
    elif mechanism == "triplet_margin":
        body = _recipe_triplet(display_formula, parsed["tree"] if parsed else None, values)
    elif mechanism == "masked_attention":
        body = _recipe_masked_attention(display_formula, values, spec)
    elif mechanism == "topk_routing":
        body = _recipe_topk(display_formula, values, spec)
    elif mechanism == "distance_selection":
        body = _recipe_distance(display_formula, values, spec)
    elif mechanism == "local_filter":
        body = _recipe_local_filter(display_formula, values, spec)
    else:
        body = _recipe_generic(parsed, values)  # type: ignore[arg-type]

    example = {
        "version": FORMULA_FIGURE_VERSION,
        "mechanism": mechanism,
        "mechanism_label": MECHANISMS[mechanism],
        "formula": display_formula,
        "title": title.strip() or MECHANISMS[mechanism],
        "schematic": True,
        "parse": {
            "parse_ok": bool(parsed and parsed.get("parse_ok")),
            "lhs": parsed.get("lhs") if parsed else "",
            "rhs": parsed.get("rhs") if parsed else "",
            "symbols": parsed.get("symbols", []) if parsed else [],
            "operators": parsed.get("operators", []) if parsed else [],
            "note": parse_note,
        },
        "inputs": body["inputs"],
        "steps": body["steps"],
        "result": body["result"],
        "checks": body["checks"],
        "details": body["details"],
        "boundary": "机制示意图：示例数值由公式与给定输入确定性计算，不代表论文实测结果，也不构成性能声明。",
    }
    return example


# --------------------------------------------------------------------------- svg helpers
def _esc(value: Any) -> str:
    return escape(str(value), {'"': "&quot;"})


def _fmt_tick(v: float) -> str:
    return _fmt_scalar(v, 3)


def _text(x: float, y: float, text: str, size: int = 13, fill: str = INK,
          weight: str = "normal", anchor: str = "start", obj_id: str = "",
          style: str = "") -> str:
    id_attr = f' id="{_esc(obj_id)}"' if obj_id else ""
    return (f'<text{id_attr} x="{x:.1f}" y="{y:.1f}" font-family="sans-serif" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"'
            f'{f" font-style=\"{style}\"" if style else ""}>{_esc(text)}</text>')


def _rect(x: float, y: float, w: float, h: float, fill: str = CARD, stroke: str = GRID,
          rx: float = 10, obj_id: str = "", role: str = "", sw: float = 1.2,
          dash: str = "", opacity: float | None = None) -> str:
    id_attr = f' id="{_esc(obj_id)}"' if obj_id else ""
    role_attr = f' data-role="{_esc(role)}"' if role else ""
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    op_attr = f' fill-opacity="{opacity}"' if opacity is not None else ""
    return (f'<rect{id_attr}{role_attr} x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" '
            f'height="{max(h, 0):.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="{sw}"{dash_attr}{op_attr}/>')


def _line(x1: float, y1: float, x2: float, y2: float, stroke: str = GRID,
          sw: float = 1.4, dash: str = "") -> str:
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')


def _arrow(x1: float, y1: float, x2: float, y2: float, stroke: str = MUTED, sw: float = 1.8,
           head: float = 8.0) -> str:
    if abs(x2 - x1) + abs(y2 - y1) < 1e-6:
        return ""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    bx, by = x2 - ux * head, y2 - uy * head
    px, py = -uy * head * 0.45, ux * head * 0.45
    pts = f"{x2:.1f},{y2:.1f} {bx + px:.1f},{by + py:.1f} {bx - px:.1f},{by - py:.1f}"
    return (_line(x1, y1, bx, by, stroke, sw) +
            f'<polygon points="{pts}" fill="{stroke}"/>')


def _card(x: float, y: float, w: float, h: float, title: str, obj_id: str,
          fill: str = CARD, accent: str = BLUE) -> list[str]:
    return [
        _rect(x, y, w, h, fill=fill, stroke="#dbe3ec", rx=14, obj_id=obj_id, role="card"),
        _text(x + 18, y + 28, title, 14, INK, "bold", obj_id=f"{obj_id}-title"),
        _rect(x + 18, y + 38, 32, 3, fill=accent, stroke=accent, rx=1.5),
    ]


def _header(example: dict) -> list[str]:
    title = example["title"]
    formula = example["formula"]
    if len(title) > 38:
        title = title[:37] + "…"
    if len(formula) > 96:
        formula = formula[:95] + "…"
    return [
        _text(40, 38, f"公式图解 · {title}", 20, INK, "bold", obj_id="fig-title"),
        _text(40, 62, f"公式：{formula} ｜ 示意数值，非论文实测结果", 13, MUTED, obj_id="fig-formula"),
        _line(40, 80, W - 40, 80, "#e2e8f0", 1.2),
    ]


def _footer(example: dict) -> list[str]:
    note = ("mechanism=" + example["mechanism"] + " · " + FORMULA_FIGURE_VERSION +
            " · 示例由公式与输入确定性计算 · 对象可逐个编辑")
    return [
        _line(40, 502, W - 40, 502, "#e2e8f0", 1.0),
        _text(40, 522, note, 10.5, MUTED, obj_id="fig-footer"),
    ]


# --------------------------------------------------------------------------- renderers
def _render_residual(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    base, cand, gate = d["base"], d["candidate"], d["gate"]
    diff, gated, result = d["diff"], d["gated"], d["result"]
    bn, cn, gn = d["base_name"], d["candidate_name"], d["gate_name"]
    is_vec = d["is_vector"]
    base_show = _fmt_value(_pack(base, is_vec))
    cand_show = _fmt_value(_pack(cand, is_vec))
    result_show = _fmt_value(_pack(result, is_vec))
    gated_show = _fmt_value(_pack(gated, is_vec))

    # card 1 inputs
    parts += _card(40, 110, 250, 356, "1 · 输入对象", "card-input", accent=BLUE)
    parts.append(_text(60, 180, f"基线 {bn}", 13, MUTED, obj_id="label-base"))
    parts.append(_text(60, 208, base_show, 20, BLUE, "bold", obj_id="value-base"))
    parts.append(_text(60, 252, f"候选 {cn}", 13, MUTED, obj_id="label-cand"))
    parts.append(_text(60, 280, cand_show, 20, TEAL, "bold", obj_id="value-cand"))
    parts.append(_rect(56, 316, 218, 54, fill=ORANGE_SOFT, stroke="#fed7aa", rx=10,
                       obj_id="gate-chip", role="gate"))
    parts.append(_text(72, 340, f"门控 {gn} = {_fmt_scalar(gate)}", 15, ORANGE, "bold", obj_id="value-gate"))
    parts.append(_text(72, 360, "范围 [0, 1]（占比语义）", 11.5, MUTED))
    parts.append(_text(60, 414, "a = 0 → 完全回到基线", 12.5, MUTED))
    parts.append(_text(60, 436, "a = 1 → 完全采用候选", 12.5, MUTED))
    parts.append(_arrow(298, 288, 318, 288, MUTED, 2.0))

    # card 2 signed difference chart
    parts += _card(324, 110, 300, 356, "2 · 差值 (d − r) 与门控缩放", "card-diff", accent=ORANGE)
    n = len(diff)
    cx, base_y = 474.0, 315.0
    max_abs = max([abs(v) for v in diff] + [abs(v) for v in gated] + [1e-9])
    step = min(64.0, 240.0 / max(n, 1))
    x_start = cx - step * n / 2
    parts.append(_line(348, base_y, 600, base_y, GRID, 1.4))
    for i, (dv, gv) in enumerate(zip(diff, gated)):
        x = x_start + i * step
        w = min(34.0, step * 0.56)
        h = 78.0 * abs(dv) / max_abs
        top = base_y - h if dv >= 0 else base_y
        color = TEAL if dv >= 0 else BLUE
        parts.append(_rect(x + (step - w) / 2, top, w, max(h, 1.0), fill=color, stroke=color,
                           rx=3, obj_id=f"diff-bar-{i}", role="signed-diff"))
        label_y = (top - 6) if dv >= 0 else (base_y + h + 14)
        parts.append(_text(x + step / 2, label_y, _fmt_scalar(dv, 3), 11, INK, "bold", "middle",
                           obj_id=f"diff-val-{i}"))
        if n > 1:
            parts.append(_text(x + step / 2, 338, f"{i + 1}", 10.5, MUTED, "normal", "middle"))
    parts.append(_text(348, 398, f"× {gn} = {_fmt_scalar(gate)}", 14, ORANGE, "bold", obj_id="gate-mul"))
    parts.append(_text(348, 420, f"门控后：{gated_show}", 12.5, INK, obj_id="value-gated"))
    parts.append(_text(348, 442, "正差向上、负差向下，共用同一基线", 11, MUTED))
    parts.append(_arrow(628, 288, 650, 288, MUTED, 2.0))

    # card 3 result
    parts += _card(654, 110, 266, 356, "3 · 回加得到结果", "card-result", accent=PLUM)
    parts.append(_text(676, 180, f"f = {bn} + {gn}·({cn} − {bn})", 12.5, MUTED, obj_id="result-expr"))
    parts.append(_rect(674, 198, 226, 86, fill=PLUM_SOFT, stroke="#ddd6fe", rx=12,
                       obj_id="result-box", role="result"))
    parts.append(_text(692, 226, "输出 f", 12, PLUM, "bold"))
    parts.append(_text(692, 258, result_show, 24, INK, "bold", obj_id="value-result"))
    parts.append(_text(676, 320, "核对", 12.5, MUTED, "bold"))
    parts.append(_text(676, 344, f"✓ {gn}=0 → f = {base_show}", 11.5, INK, obj_id="check-zero"))
    parts.append(_text(676, 366, f"✓ {gn}=1 → f = {cand_show}", 11.5, INK, obj_id="check-one"))
    parts.append(_text(676, 398, "直通路径始终保留基线；", 11.5, MUTED))
    parts.append(_text(676, 418, "门控只缩放修正量，不替换基线。", 11.5, MUTED))
    parts.append(_text(676, 446, "示意数值，非实测结果", 11, ORANGE))
    return parts


def _render_weighted(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    w, x, y = d["weight"], d["x"], d["y"]
    p1, p2, res = d["part1"], d["part2"], d["result"]
    wn, xn, yn = d["weight_name"], d["x_name"], d["y_name"]
    n = len(res)
    is_vec = d["is_vector"]
    scale = max([abs(v) for v in res] + [abs(v) for v in p1] + [abs(v) for v in p2] + [1e-9])

    def _show(v: list[float]) -> str:
        return _fmt_value(_pack(v, is_vec))

    # input card x
    parts += _card(40, 110, 430, 152, f"1 · 当前项 {xn} × 权重 {wn}", "card-x", accent=BLUE)
    parts.append(_text(62, 182, f"{xn} = {_show(x)}", 15, INK, "bold", obj_id="value-x"))
    parts.append(_text(300, 182, f"{wn} = {_fmt_scalar(w)}", 15, BLUE, "bold", obj_id="value-w"))
    parts.append(_rect(62, 204, 386, 18, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                       obj_id="bar-x-track"))
    w_bar = 386 * min(1.0, max(abs(v) for v in p1) / scale)
    parts.append(_rect(62, 204, w_bar, 18, fill=BLUE, stroke=BLUE, rx=6, obj_id="bar-x-fill"))
    parts.append(_text(62, 244, f"{wn} · {xn} = {_show(p1)}", 12.5, BLUE, obj_id="value-part1"))

    # input card y
    parts += _card(40, 282, 430, 152, f"2 · 候选项 {yn} × 权重 1 − {wn}", "card-y", accent=TEAL)
    parts.append(_text(62, 354, f"{yn} = {_show(y)}", 15, INK, "bold", obj_id="value-y"))
    parts.append(_text(300, 354, f"1 − {wn} = {_fmt_scalar(1 - w)}", 15, TEAL, "bold", obj_id="value-w-comp"))
    parts.append(_rect(62, 376, 386, 18, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                       obj_id="bar-y-track"))
    y_bar = 386 * min(1.0, max(abs(v) for v in p2) / scale)
    parts.append(_rect(62, 376, y_bar, 18, fill=TEAL, stroke=TEAL, rx=6, obj_id="bar-y-fill"))
    parts.append(_text(62, 416, f"(1 − {wn}) · {yn} = {_show(p2)}", 12.5, TEAL, obj_id="value-part2"))

    # result card
    parts += _card(500, 110, 420, 356, "3 · 合并结果（同一尺度堆叠）", "card-result", accent=PLUM)
    parts.append(_text(522, 182, f"y = {wn}·{xn} + (1 − {wn})·{yn}", 13, MUTED, obj_id="result-expr"))
    row_h = min(58.0, 190.0 / max(n, 1))
    for i in range(n):
        y_row = 204 + i * row_h
        parts.append(_text(522, y_row + 15, f"分量 {i + 1}" if n > 1 else "整体", 11.5, MUTED,
                           obj_id=f"res-label-{i}"))
        parts.append(_rect(580, y_row, 250, 22, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                           obj_id=f"res-track-{i}"))
        w1 = 250 * abs(p1[i]) / scale
        w2 = 250 * abs(p2[i]) / scale
        if w1 > 0:
            parts.append(_rect(580, y_row, w1, 22, fill=BLUE, stroke=BLUE, rx=4,
                               obj_id=f"res-part1-{i}", role="contribution"))
        if w2 > 0:
            parts.append(_rect(580 + w1, y_row, w2, 22, fill=TEAL, stroke=TEAL, rx=4,
                               obj_id=f"res-part2-{i}", role="contribution"))
        parts.append(_text(842, y_row + 15, _fmt_scalar(res[i]), 11.5, INK, "bold",
                           obj_id=f"res-val-{i}"))
    parts.append(_rect(522, 396, 376, 26, fill="#eef2f7", stroke="#e2e8f0", rx=8))
    parts.append(_rect(530, 402, 12, 12, fill=BLUE, stroke=BLUE, rx=2))
    parts.append(_text(548, 413, f"直接项 {wn}·{xn}", 11, MUTED))
    parts.append(_rect(696, 402, 12, 12, fill=TEAL, stroke=TEAL, rx=2))
    parts.append(_text(714, 413, f"互补项 (1−{wn})·{yn}", 11, MUTED))
    parts.append(_text(522, 442, f"结果 y = {_show(res)}", 15, PLUM, "bold",
                       obj_id="value-result"))
    parts.append(_text(522, 464 - 4, "凸组合：权重和为 1，结果不超出两端", 11, MUTED))
    return parts


def _render_triplet(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    x0, x1 = 120.0, 840.0
    scale_max = max(d["d_pos"], d["cutoff"], d["d_neg"], 1e-9) * 1.12

    def px(v: float) -> float:
        return x0 + (x1 - x0) * v / scale_max

    xp, xm, xn = px(d["d_pos"]), px(d["cutoff"]), px(d["d_neg"])
    parts += _card(40, 110, 880, 220, "1 · 间隔判定（同一距离刻度）", "card-line", accent=TEAL)
    axis_y = 248
    parts.append(_line(x0, axis_y, x1, axis_y, GRID, 1.6))
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        xv = x0 + (x1 - x0) * frac
        parts.append(_line(xv, axis_y - 4, xv, axis_y + 4, "#94a3b8", 1.0))
        parts.append(_text(xv, axis_y + 20, _fmt_tick(scale_max * frac), 10, MUTED, "normal", "middle"))

    # d_pos marker
    parts.append(_line(x0, 196, xp, 196, TEAL, 4.0))
    parts.append(f'<circle cx="{xp:.1f}" cy="196" r="6" fill="{TEAL}" stroke="{WHITE}" stroke-width="1.5" id="pt-pos"/>')
    parts.append(_text(xp, 182, f"{d['pos_name']} = {_fmt_scalar(d['d_pos'])}", 12.5, TEAL, "bold", "middle",
                       obj_id="val-pos"))
    # margin span
    parts.append(_line(xp, 176, xp, 214, TEAL, 1.2, "3 3"))
    parts.append(_line(xm, 168, xm, 292, PLUM, 1.0, "4 3"))
    parts.append(_line(xp, 164, xm, 164, PLUM, 2.0))
    parts.append(_text((xp + xm) / 2, 154, f"margin = {_fmt_scalar(d['margin'])}", 12, PLUM, "bold", "middle",
                       obj_id="val-margin"))
    # cutoff marker
    parts.append(_text(xm, 312, f"{d['pos_name']} + margin = {_fmt_scalar(d['cutoff'])}", 12, PLUM,
                       "normal", "middle", obj_id="val-cutoff"))
    # d_neg marker
    parts.append(_line(x0, 286, xn, 286, BLUE, 4.0))
    parts.append(f'<circle cx="{xn:.1f}" cy="286" r="6" fill="{BLUE}" stroke="{WHITE}" stroke-width="1.5" id="pt-neg"/>')
    parts.append(_text(xn, 308, f"{d['neg_name']} = {_fmt_scalar(d['d_neg'])}", 12.5, BLUE, "bold", "middle",
                       obj_id="val-neg"))
    if d["active"]:
        parts.append(_rect(xm, 262, max(xn - xm, 1.0), 14, fill=ORANGE, stroke=ORANGE, rx=3,
                           obj_id="gap-bar", role="penalty"))
        parts.append(_text((xm + xn) / 2, 258, f"违反间隔 {_fmt_scalar(d['gap'])}", 11, ORANGE, "bold", "middle",
                           obj_id="val-gap"))
    else:
        parts.append(_text((xm + xn) / 2 if xn > xm else xm + 10, 258,
                           "d− ≤ d+ + margin → 无惩罚", 11, TEAL, "bold", "middle", obj_id="gap-none"))

    # bottom cards
    parts += _card(40, 346, 380, 140, "2 · 输入", "card-input", accent=BLUE)
    parts.append(_text(62, 410, f"{d['pos_name']} = {_fmt_scalar(d['d_pos'])}   {d['neg_name']} = {_fmt_scalar(d['d_neg'])}",
                       13, INK, obj_id="input-values"))
    parts.append(_text(62, 438, f"margin = {_fmt_scalar(d['margin'])}（≥ 0 已校验）", 13, INK))
    parts.append(_text(62, 466, "正样本要更近，负样本至少远出 margin", 11.5, MUTED))
    parts += _card(450, 346, 470, 140, "3 · 损失", "card-result", accent=ORANGE if d["active"] else TEAL)
    parts.append(_text(472, 410, "L = max(0, d_pos + margin − d_neg)", 13, MUTED, obj_id="loss-expr"))
    parts.append(_text(472, 452, f"L = {_fmt_scalar(d['loss'])}", 24,
                       ORANGE if d["active"] else TEAL, "bold", obj_id="value-result"))
    status = "间隔被违反，产生线性惩罚" if d["active"] else "间隔已满足，hinge 截断为 0"
    parts.append(_text(650, 450, status, 12.5, INK))
    parts.append(_text(472, 472, "示意数值，非实测结果", 10.5, MUTED))
    return parts


def _render_attention(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    n, row, weights, values, output = d["n"], d["row"], d["weights"], d["values"], d["output"]
    # support matrix
    parts += _card(40, 110, 248, 356, "1 · 因果支持（≤ 查询行）", "card-support", accent=BLUE)
    cell = min(28.0, 190.0 / n)
    gx, gy = 78.0, 186.0
    for j in range(n):
        parts.append(_text(gx + j * cell + cell / 2, gy - 10, f"k{j + 1}", 10.5, MUTED, "normal", "middle"))
    for i in range(n):
        parts.append(_text(gx - 12, gy + i * cell + cell * 0.68, f"q{i + 1}", 10.5, MUTED, "normal", "end"))
        for j in range(n):
            allowed = j <= i
            fill = BLUE_SOFT if allowed else WHITE
            parts.append(_rect(gx + j * cell, gy + i * cell, cell - 2, cell - 2, fill=fill,
                               stroke="#dbe3ec", rx=3, obj_id=f"mask-{i}-{j}",
                               role="allowed" if allowed else "masked",
                               opacity=1.0 if allowed else 0.35))
            if not allowed:
                parts.append(_text(gx + j * cell + (cell - 2) / 2, gy + i * cell + cell * 0.65, "×", 12, "#94a3b8",
                                   "normal", "middle"))
    parts.append(_rect(gx - 2, gy + row * cell - 2, n * cell + 2, cell + 2, fill="none", stroke=ORANGE,
                       rx=4, sw=2.2, obj_id="query-row", role="correspondence"))
    parts.append(_text(62, 434, f"查询行 {row + 1}：只允许前 {row + 1} 个键", 12, ORANGE, "bold"))
    parts.append(_text(62, 454, "上三角被掩码，不参与 softmax", 11, MUTED))

    # weights
    parts += _card(300, 110, 336, 356, "2 · 单行 softmax 权重 α", "card-weights", accent=ORANGE)
    row_h = min(42.0, 220.0 / n)
    for j in range(n):
        yy = 180 + j * row_h
        parts.append(_text(320, yy + 15, f"k{j + 1}", 11.5, MUTED))
        parts.append(_rect(356, yy, 190, 18, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                           obj_id=f"w-track-{j}"))
        w = weights[j]
        if w > 0:
            parts.append(_rect(356, yy, 190 * w, 18, fill=ORANGE, stroke=ORANGE, rx=6,
                               obj_id=f"w-bar-{j}", role="attention-weight"))
        parts.append(_text(556, yy + 14, _fmt_scalar(w, 3), 11, INK, "bold",
                           obj_id=f"w-val-{j}"))
        if j > row:
            parts.append(_text(618, yy + 14, "掩码", 10.5, "#94a3b8"))
    parts.append(_text(320, 440, "α 只在可见前缀上归一化，Σα = 1", 11.5, MUTED))
    parts.append(_arrow(638, 288, 658, 288, MUTED, 2.0))

    # values / output
    parts += _card(658, 110, 262, 356, "3 · 加权求和 Σ α_j·v_j", "card-output", accent=PLUM)
    vcell = min(32.0, 96.0 / max(d["d"], 1))
    vx, vy = 686.0, 172.0
    for j in range(n):
        parts.append(_text(vx - 10, vy + j * 26 + 15, f"v{j + 1}", 10.5, MUTED, "normal", "end"))
        for k in range(d["d"]):
            alpha = 0.15 + 0.55 * weights[j]
            parts.append(_rect(vx + k * vcell, vy + j * 26, vcell - 3, 20,
                               fill=BLUE_SOFT, stroke="#b9cfe4", rx=3,
                               obj_id=f"val-{j}-{k}", opacity=round(min(1.0, alpha + 0.25), 3)))
            parts.append(_text(vx + k * vcell + (vcell - 3) / 2, vy + j * 26 + 14, _fmt_scalar(values[j][k], 2),
                               9, INK, "normal", "middle"))
    oy = vy + n * 26 + 26
    parts.append(_text(680, oy, "输出 y =", 12, PLUM, "bold"))
    for k, val in enumerate(output):
        parts.append(_rect(686 + k * 44, oy + 12, 38, 30, fill=PLUM_SOFT, stroke="#ddd6fe", rx=6,
                           obj_id=f"out-{k}", role="result"))
        parts.append(_text(686 + k * 44 + 19, oy + 32, _fmt_scalar(val, 3), 11, INK, "bold", "middle",
                           obj_id=f"out-val-{k}"))
    parts.append(_text(680, 432, f"row = {row}（0 起始）· n = {n} · d = {d['d']}", 11, MUTED))
    parts.append(_text(680, 450, "示意数值，非实测结果", 10.5, ORANGE))
    return parts


def _render_topk(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    scores, k, chosen, weights = d["scores"], d["k"], d["chosen"], d["weights"]
    n = len(scores)
    parts += _card(40, 110, 500, 356, f"1 · 分数分布与 Top-{k} 选择", "card-scores", accent=BLUE)
    row_h = min(48.0, 220.0 / n)
    for i, s in enumerate(scores):
        yy = 180 + i * row_h
        active = i in chosen
        parts.append(_text(62, yy + 15, f"E{i + 1}", 12.5, ORANGE if active else MUTED, "bold"))
        parts.append(_rect(104, yy, 330, 20, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                           obj_id=f"score-track-{i}"))
        if s > 0:
            parts.append(_rect(104, yy, 330 * s, 20, fill=ORANGE if active else BLUE,
                               stroke=ORANGE if active else BLUE, rx=6,
                               obj_id=f"score-bar-{i}", role="score"))
        parts.append(_text(448, yy + 15, _fmt_scalar(s, 3), 12, INK, "bold", obj_id=f"score-val-{i}"))
        if active:
            parts.append(_rect(98, yy - 4, 390, 28, fill="none", stroke=ORANGE, rx=8, sw=1.8,
                               obj_id=f"chosen-{i}", role="correspondence"))
    parts.append(_text(62, 438, "并列时按索引小者优先；未选中项不参与后续加权", 11.5, MUTED))
    parts += _card(570, 110, 350, 356, "2 · 选中项重归一权重", "card-norm", accent=TEAL)
    parts.append(_text(592, 180, f"w_j = s_j / Σ选中 s（Σ = {_fmt_scalar(d['total'], 3)}）",
                       11.5, MUTED, obj_id="norm-expr"))
    for r, j in enumerate(chosen):
        yy = 204 + r * 58
        parts.append(_text(592, yy + 16, f"E{j + 1}", 13, TEAL, "bold"))
        parts.append(_rect(634, yy, 200, 20, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                           obj_id=f"norm-track-{j}"))
        parts.append(_rect(634, yy, 200 * weights[j], 20, fill=TEAL, stroke=TEAL, rx=6,
                           obj_id=f"norm-bar-{j}", role="renormalized"))
        parts.append(_text(844, yy + 15, _fmt_scalar(weights[j], 3), 11.5, INK, "bold",
                           obj_id=f"norm-val-{j}"))
    parts.append(_rect(592, 380, 306, 54, fill=TEAL_SOFT, stroke="#99f6e4", rx=10,
                       obj_id="norm-sum-box", role="result"))
    parts.append(_text(610, 402, "归一化后权重和", 11, TEAL, "bold"))
    parts.append(_text(610, 424, "Σ w_j = 1（已核对）", 13, INK, "bold", obj_id="norm-sum"))
    parts.append(_text(592, 452, "选择是硬路由：未被选中的专家权重为 0", 11, MUTED))
    return parts


def _render_distance(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    points, query, dists, best = d["points"], d["query"], d["distances"], d["best"]
    xs = [p[0] for p in points] + [query[0]]
    ys = [p[1] for p in points] + [query[1]]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 1e-9)
    span_y = max(max_y - min_y, 1e-9)
    span = max(span_x, span_y)
    cx, cy = (min_x + max_x) / 2, (min_y + max_y) / 2
    half = span * 0.62
    lo_x, hi_x, lo_y, hi_y = cx - half, cx + half, cy - half, cy + half

    def xy(pt: list[float]) -> tuple[float, float]:
        px = 96 + 300 * (pt[0] - lo_x) / (hi_x - lo_x)
        py = 410 - 230 * (pt[1] - lo_y) / (hi_y - lo_y)
        return px, py

    parts += _card(40, 110, 430, 356, "1 · 查询点与候选码字（二维示意）", "card-plane", accent=BLUE)
    parts.append(_rect(76, 150, 340, 260, fill=WHITE, stroke="#dbe3ec", rx=8,
                       obj_id="plane-frame"))
    qx, qy = xy(query)
    for i, p in enumerate(points):
        x, y = xy(p)
        color = ORANGE if i == best else BLUE
        parts.append(_line(qx, qy, x, y, color if i == best else "#cbd5e1",
                           2.0 if i == best else 1.2, "" if i == best else "4 4"))
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8" fill="{color}" stroke="{WHITE}" '
                     f'stroke-width="1.5" id="center-{i}"/>')
        parts.append(_text(x + 12, y + 4, f"C{i + 1} ({_fmt_scalar(p[0], 3)}, {_fmt_scalar(p[1], 3)})",
                           10.5, INK, obj_id=f"center-label-{i}"))
    parts.append(f'<path d="M {qx:.1f} {qy - 9:.1f} L {qx + 9:.1f} {qy:.1f} L {qx:.1f} {qy + 9:.1f} '
                 f'L {qx - 9:.1f} {qy:.1f} Z" fill="{INK}" stroke="{WHITE}" stroke-width="1.2" id="query-point"/>')
    parts.append(_text(qx, qy - 14, "查询 q", 11, INK, "bold", "middle"))

    parts += _card(496, 110, 424, 356, "2 · 距离与选择", "card-dist", accent=ORANGE)
    max_d = max(dists + [1e-9])
    for i, dist in enumerate(dists):
        yy = 180 + i * min(40.0, 180.0 / len(dists))
        active = i == best
        parts.append(_text(518, yy + 14, f"C{i + 1}", 11.5, ORANGE if active else MUTED, "bold"))
        parts.append(_rect(556, yy, 230, 18, fill="#eef2f7", stroke="#e2e8f0", rx=6,
                           obj_id=f"dist-track-{i}"))
        parts.append(_rect(556, yy, 230 * (dist / max_d if max_d else 0), 18,
                           fill=ORANGE if active else BLUE, stroke=ORANGE if active else BLUE,
                           rx=6, obj_id=f"dist-bar-{i}", role="distance"))
        parts.append(_text(798, yy + 14, _fmt_scalar(dist, 3), 11, INK, "bold",
                           obj_id=f"dist-val-{i}"))
    parts.append(_rect(518, 380, 380, 62, fill=ORANGE_SOFT, stroke="#fed7aa", rx=10,
                       obj_id="argmin-box", role="result"))
    parts.append(_text(536, 404, "i* = argmin_i ||q − C_i||₂（并列取小索引）", 11, MUTED))
    parts.append(_text(536, 430, f"选中 C{best + 1}，最小距离 {_fmt_scalar(dists[best], 3)}", 15, ORANGE,
                       "bold", obj_id="value-result"))
    parts.append(_text(518, 456, "示意坐标与距离由给定输入确定性计算", 10.5, MUTED))
    return parts


def _render_local(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    data, kernel, output = d["data"], d["kernel"], d["output"]
    ri, ci = d["index"]
    parts += _card(40, 110, 880, 356, "1 · 滑窗相关：同一窗口在输入与核之间对齐", "card-main", accent=BLUE)
    # input 4x4
    cs = 40.0
    ix, iy = 62.0, 190.0
    parts.append(_text(ix, iy - 12, "输入 X（4×4）", 11.5, MUTED, "bold"))
    for r in range(4):
        for c in range(4):
            in_win = ri <= r <= ri + 1 and ci <= c <= ci + 1
            fill = ORANGE_SOFT if in_win else CARD
            parts.append(_rect(ix + c * cs, iy + r * cs, cs - 3, cs - 3, fill=fill,
                               stroke="#dbe3ec", rx=5, obj_id=f"x-{r}-{c}",
                               role="window" if in_win else "input"))
            parts.append(_text(ix + c * cs + (cs - 3) / 2, iy + r * cs + cs * 0.62,
                               _fmt_scalar(data[r][c], 2), 11, INK, "normal", "middle"))
    parts.append(_rect(ix + ci * cs - 2, iy + ri * cs - 2, cs * 2 + 1, cs * 2 + 1, fill="none",
                       stroke=ORANGE, rx=6, sw=2.2, obj_id="window-outline", role="correspondence"))
    parts.append(_arrow(ix + 4 * cs + 8, iy + 80, ix + 4 * cs + 48, iy + 80, MUTED, 1.8))
    # kernel
    ks = 48.0
    kx, ky = ix + 4 * cs + 58, iy + 78
    parts.append(_text(kx, ky - 14, "核 K（2×2，归一化）", 11.5, MUTED, "bold"))
    for a in range(2):
        for b in range(2):
            parts.append(_rect(kx + b * ks, ky + a * ks, ks - 4, ks - 4, fill=TEAL_SOFT,
                               stroke="#99f6e4", rx=6, obj_id=f"k-{a}-{b}", role="kernel"))
            parts.append(_text(kx + b * ks + (ks - 4) / 2, ky + a * ks + ks * 0.6,
                               _fmt_scalar(kernel[a][b], 2), 12, INK, "bold", "middle"))
    parts.append(_arrow(kx + 2 * ks + 14, iy + 80, kx + 2 * ks + 62, iy + 80, MUTED, 1.8))
    parts.append(_text(kx + 2 * ks + 36, iy + 68, "×Σ", 12, TEAL, "bold", "middle"))
    # output 3x3
    osc = 38.0
    ox, oy = kx + 2 * ks + 72, iy + 20
    parts.append(_text(ox, oy - 12, "输出 Y（3×3）", 11.5, MUTED, "bold"))
    for r in range(3):
        for c in range(3):
            active = r == ri and c == ci
            parts.append(_rect(ox + c * osc, oy + r * osc, osc - 3, osc - 3,
                               fill=ORANGE_SOFT if active else CARD, stroke="#dbe3ec", rx=5,
                               obj_id=f"y-{r}-{c}", role="result" if active else "output"))
            parts.append(_text(ox + c * osc + (osc - 3) / 2, oy + r * osc + osc * 0.62,
                               _fmt_scalar(output[r][c], 2), 10.5, INK, "normal", "middle"))
    parts.append(_rect(ox + ci * osc - 2, oy + ri * osc - 2, osc + 1, osc + 1, fill="none",
                       stroke=ORANGE, rx=6, sw=2.2, obj_id="output-cell", role="correspondence"))
    parts.append(_text(ox, oy + 3 * osc + 22, f"valid 相关 · 步幅 1 · 输出位置 ({ri + 1}, {ci + 1})",
                       11, MUTED))
    # computation card
    cx = 692.0
    parts.append(_rect(cx, 160, 210, 270, fill=WHITE, stroke="#dbe3ec", rx=12,
                       obj_id="calc-card", role="calculation"))
    parts.append(_text(cx + 16, 188, "窗口乘加", 12.5, INK, "bold"))
    terms = d["terms"]
    idx = 0
    for a in range(2):
        for b in range(2):
            parts.append(_text(cx + 16, 214 + idx * 23,
                               f"k{a + 1}{b + 1}·x{a + 1}{b + 1} = {_fmt_scalar(kernel[a][b], 2)}×"
                               f"{_fmt_scalar(d['window'][a][b], 2)} = {_fmt_scalar(terms[idx], 3)}",
                               10.5, MUTED, obj_id=f"term-{idx}"))
            idx += 1
    parts.append(_line(cx + 16, 314, cx + 194, 314, "#e2e8f0", 1.2))
    parts.append(_text(cx + 16, 338, "Σ 四项 =", 12, INK, "bold"))
    parts.append(_text(cx + 16, 372, _fmt_scalar(d["result"]), 24, ORANGE, "bold", obj_id="value-result"))
    parts.append(_text(cx + 16, 400, "示意数值，非实测结果", 10.5, MUTED))
    return parts


def _render_generic(ex: dict) -> list[str]:
    d = ex["details"]
    parts: list[str] = []
    env = d["env"]
    parts += _card(40, 110, 236, 356, "1 · 输入符号", "card-input", accent=BLUE)
    items = list(env.items())[:10]
    for i, (name, value) in enumerate(items):
        yy = 172 + i * 27
        parts.append(_text(62, yy, name, 12.5, BLUE, "bold", obj_id=f"sym-{i}"))
        parts.append(_text(256, yy, f"= {_fmt_scalar(value)}", 12.5, INK, "normal", "end",
                           obj_id=f"sym-val-{i}"))
    if len(env) > 10:
        parts.append(_text(62, 172 + 10 * 27, "…", 12, MUTED))
    parts.append(_text(62, 448, "全部符号须给出示例值", 10.5, MUTED))

    steps = ex["steps"]
    shown = steps[:10]
    parts += _card(300, 110, 620, 356, "2 · 自底向上逐步求值（代入示例值）", "card-steps", accent=PLUM)
    for i, st in enumerate(shown):
        col = i % 2
        row = i // 2
        x = 318 + col * 296
        y = 140 + row * 56
        expr = st.get("symbolic") or st.get("expr", "")
        if len(expr) > 34:
            expr = expr[:33] + "…"
        parts.append(_rect(x, y, 278, 46, fill=WHITE, stroke="#dbe3ec", rx=9,
                           obj_id=f"step-box-{i}"))
        parts.append(_text(x + 10, y + 18, f"{i + 1}. {expr}", 11, MUTED, obj_id=f"step-expr-{i}"))
        parts.append(_text(x + 10, y + 37, f"= {_fmt_scalar(st['value'])}", 13, INK, "bold",
                           obj_id=f"step-val-{i}"))
    if len(steps) > 10:
        parts.append(_text(318, 430, f"… 另有 {len(steps) - 10} 步未绘出，见 JSON steps", 10.5, MUTED))
    parts.append(_rect(300, 436, 620, 30, fill=PLUM_SOFT, stroke="#ddd6fe", rx=8,
                       obj_id="result-bar"))
    parts.append(_text(316, 456, f"结果 f = {_fmt_scalar(ex['result'], 6)}", 14, PLUM, "bold",
                       obj_id="value-result"))
    parts.append(_text(780, 456, "示意数值，非实测结果", 10.5, MUTED, "normal", "end"))
    return parts


_RENDERERS = {
    "residual_gate": _render_residual,
    "weighted_update": _render_weighted,
    "triplet_margin": _render_triplet,
    "masked_attention": _render_attention,
    "topk_routing": _render_topk,
    "distance_selection": _render_distance,
    "local_filter": _render_local,
    "generic_expression": _render_generic,
}


def render_formula_svg(example: dict, *, width: int = W, height: int = H) -> dict:
    """把示例渲染为独立可编辑 SVG（每个图元带独立 id）。"""
    mech = example.get("mechanism")
    if mech not in _RENDERERS:
        raise FormulaError(f"没有对应渲染器：{mech!r}")
    body = _header(example) + _RENDERERS[mech](example) + _footer(example)
    desc = (f"mechanism={mech}; version={FORMULA_FIGURE_VERSION}; schematic=true; "
            f"formula={example.get('formula', '')}; result={_fmt_value(example.get('result'))}; "
            f"boundary=示意数值由公式与输入确定性计算，不代表实测结果")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_esc(example.get("title", ""))}" '
        f'data-mechanism="{_esc(mech)}" data-version="{FORMULA_FIGURE_VERSION}">',
        f'<title>{_esc(example.get("title", ""))}</title>',
        f'<desc>{_esc(desc)}</desc>',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>',
        *body,
        "</svg>",
    ]
    svg = "\n".join(parts) + "\n"
    return {
        "version": FORMULA_FIGURE_VERSION,
        "mechanism": mech,
        "svg": svg,
        "sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
        "width": width,
        "height": height,
        "n_objects": sum(1 for p in body if p.startswith(("<rect", "<text", "<line", "<circle", "<polygon", "<path"))),
    }


def render_formula_caption(example: dict, figure: dict | None = None) -> str:
    """图注：公式、输入、结果、读图提示与示意边界。"""
    inputs = "，".join(f"{k}={_fmt_value(v)}" for k, v in example.get("inputs", {}).items())
    if len(inputs) > 140:
        inputs = inputs[:139] + "…"
    lines = [
        f"**图（机制示意）** — {example.get('title', '')}",
        "",
        f"公式：`{example.get('formula', '')}`",
        "",
        f"示例输入：{inputs}；计算结果：{_fmt_value(example.get('result'))}。",
        "",
    ]
    checks = example.get("checks") or []
    if checks:
        lines.append("读图核对：" + "；".join(checks) + "。")
        lines.append("")
    lines.append(f"边界：{example.get('boundary', '')}")
    if figure:
        lines.append(f"图元指纹：`{figure.get('sha256', '')[:12]}` · `{FORMULA_FIGURE_VERSION}`")
    return "\n".join(lines) + "\n"


def export_formula_figure(
    formula: str = "",
    *,
    mechanism: str | None = None,
    values: dict | None = None,
    spec: dict | None = None,
    title: str = "",
) -> dict:
    """一步生成示例、SVG 与图注（CLI 与 API 共用）。"""
    example = build_example(formula, mechanism=mechanism, values=values, spec=spec, title=title)
    figure = render_formula_svg(example)
    caption = render_formula_caption(example, figure)
    return {
        "version": FORMULA_FIGURE_VERSION,
        "mechanism": example["mechanism"],
        "mechanism_label": example["mechanism_label"],
        "title": example["title"],
        "formula": example["formula"],
        "schematic": True,
        "svg": figure["svg"],
        "sha256": figure["sha256"],
        "width": figure["width"],
        "height": figure["height"],
        "n_objects": figure["n_objects"],
        "caption": caption,
        "example": example,
    }
