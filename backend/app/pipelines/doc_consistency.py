"""项目文档一致性扫描（借鉴 nature-skills 的 consistency-sweep 与 check_consistency.py）。

多轮修订后的文档会悄悄积累不一致：同一概念多种写法、同一数值不同小数位、同一
长度混用两种单位。本模块做纯机械扫描，只报"待核对"警告，不自动改写——同一数值
可能本就是两个不同指标，两个术语也可能确实指两个概念，必须人工看上下文。

三类扫描：
1. 术语变体  check_term_groups     —— 同一术语组出现多种写法
   （默认：this study/this work/this paper/this article；standard deviation/SD/Std）
2. 数值精度  check_numeric_precision —— 同一数值出现不同小数位（如 29 与 29.0）
3. 单位混用  check_length_units      —— 同一长度用不同单位书写（如 35 mm 与 3.5 cm）

与其它检查一致：纯函数、零 IO、零联网；Markdown 代码块与 LaTeX 注释不计入扫描。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable, Mapping

DOC_CONSISTENCY_VERSION = "doc-consistency-lex-v1"

DEFAULT_TERM_GROUPS: dict[str, tuple[str, ...]] = {
    "self-reference": ("this study", "this work", "this paper", "this article"),
    "standard-deviation": ("standard deviation", "SD", "Std"),
}

LENGTH_FACTORS_METRES: dict[str, Decimal] = {
    "um": Decimal("0.000001"),
    "mm": Decimal("0.001"),
    "cm": Decimal("0.01"),
    "m": Decimal("1"),
}

NUMBER_PATTERN = re.compile(r"(?<![\w.])([+-]?(?:\d+\.\d+|\d+))(?!\w|\.\d)")

LENGTH_PATTERN = re.compile(
    r"(?<![\w.])([+-]?(?:\d+\.\d+|\d+))\s*(?:\\,\s*)?"
    r"(?:\\(?:mathrm|text)\s*\{\s*)?(μm|µm|um|mm|cm|m)(?:\s*\})?"
    r"(?![A-Za-z])",
)
# 注意：上面的单位匹配区分大小写，避免 "mM"（毫摩尔）被读成 "mm"。


@dataclass(frozen=True)
class Occurrence:
    """一次命中：来源标识 + 行号（1 起） + 原文片段。"""

    source: str
    line: int
    value: str

    def label(self) -> str:
        return f"{self.source}:{self.line}: {self.value}"


@dataclass(frozen=True)
class ConsistencyFinding:
    """一条一致性警告。"""

    code: str
    message: str
    evidence: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message,
                "evidence": list(self.evidence)}


def visible_lines(text: str) -> Iterable[tuple[int, str]]:
    """逐行产出可见文本：跳过 Markdown 围栏代码块，去掉未转义的 LaTeX 注释。"""
    in_fence = False
    for line_number, raw_line in enumerate((text or "").splitlines(), 1):
        if re.match(r"^\s*```", raw_line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        yield line_number, re.sub(r"(?<!\\)%.*$", "", raw_line)


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    escaped = re.escape(phrase).replace(r"\ ", r"\s+")
    prefix = r"(?<![\w-])" if phrase[0].isalnum() else ""
    suffix = r"(?![\w-])" if phrase[-1].isalnum() else ""
    return re.compile(prefix + escaped + suffix, re.IGNORECASE)


def find_phrase_occurrences(
    sources: Mapping[str, str], phrase: str
) -> list[Occurrence]:
    pattern = _phrase_pattern(phrase)
    found: list[Occurrence] = []
    for source, text in sources.items():
        for line_number, line in visible_lines(text):
            for match in pattern.finditer(line):
                found.append(Occurrence(source, line_number, match.group(0)))
    return found


def check_term_groups(
    sources: Mapping[str, str],
    groups: Mapping[str, tuple[str, ...]] | None = None,
) -> list[ConsistencyFinding]:
    """同一术语组里出现两种及以上写法时给出一条警告。"""
    findings: list[ConsistencyFinding] = []
    for group_name, variants in (groups or {}).items():
        present: list[tuple[str, list[Occurrence]]] = []
        for variant in variants:
            occurrences = find_phrase_occurrences(sources, variant)
            if occurrences:
                present.append((variant, occurrences))
        if len(present) < 2:
            continue
        counts = ", ".join(f"{variant}={len(items)}" for variant, items in present)
        evidence = tuple(
            occurrence.label()
            for _, items in present
            for occurrence in items[:3]
        )
        findings.append(ConsistencyFinding(
            code="term_variants_present",
            message=f"术语组「{group_name}」出现多种写法：{counts}；核对是否指同一概念并统一",
            evidence=evidence,
        ))
    return findings


def _decimal_places(token: str) -> int:
    unsigned = token.lstrip("+-")
    return len(unsigned.partition(".")[2]) if "." in unsigned else 0


def check_numeric_precision(sources: Mapping[str, str]) -> list[ConsistencyFinding]:
    """同一数值（数值相等）出现不同小数位时给出警告，如 29 与 29.0、0.775 与 0.7750。"""
    values: dict[Decimal, dict[int, list[Occurrence]]] = {}
    for source, text in sources.items():
        for line_number, line in visible_lines(text):
            for match in NUMBER_PATTERN.finditer(line):
                token = match.group(1)
                try:
                    value = Decimal(token)
                except InvalidOperation:
                    continue
                places = _decimal_places(token)
                values.setdefault(value, {}).setdefault(places, []).append(
                    Occurrence(source, line_number, token)
                )

    findings: list[ConsistencyFinding] = []
    for value, precision_groups in values.items():
        if len(precision_groups) < 2:
            continue
        summary = ", ".join(
            f"{places} 位小数={len(items)}"
            for places, items in sorted(precision_groups.items())
        )
        evidence = tuple(
            occurrence.label()
            for _, items in sorted(precision_groups.items())
            for occurrence in items[:3]
        )
        findings.append(ConsistencyFinding(
            code="numeric_precision_variant",
            message=f"数值 {value} 出现多种精度：{summary}；确认是否同一指标并统一小数位",
            evidence=evidence,
        ))
    return findings


def _normalized_unit(unit: str) -> str:
    low = unit.lower()
    return "um" if low in {"μm", "µm"} else low


def check_length_units(sources: Mapping[str, str]) -> list[ConsistencyFinding]:
    """同一长度（换算为米后相等）用不同单位书写时给出警告，如 35 mm 与 3.5 cm。"""
    values: dict[Decimal, dict[str, list[Occurrence]]] = {}
    for source, text in sources.items():
        for line_number, line in visible_lines(text):
            for match in LENGTH_PATTERN.finditer(line):
                number, raw_unit = match.groups()
                unit = _normalized_unit(raw_unit)
                metres = Decimal(number) * LENGTH_FACTORS_METRES[unit]
                values.setdefault(metres, {}).setdefault(unit, []).append(
                    Occurrence(source, line_number, match.group(0))
                )

    findings: list[ConsistencyFinding] = []
    for metres, unit_groups in values.items():
        if len(unit_groups) < 2:
            continue
        counts = ", ".join(
            f"{unit}={len(items)}" for unit, items in sorted(unit_groups.items())
        )
        evidence = tuple(
            occurrence.label()
            for _, items in sorted(unit_groups.items())
            for occurrence in items[:3]
        )
        findings.append(ConsistencyFinding(
            code="equivalent_length_unit_variant",
            message=f"等值长度 {metres} m 出现多种单位：{counts}；核对并在全篇统一单位",
            evidence=evidence,
        ))
    return findings


def run_consistency_checks(
    sources: Mapping[str, str],
    term_groups: Mapping[str, tuple[str, ...]] | None = None,
) -> list[ConsistencyFinding]:
    """跑完三类扫描；term_groups 为空时只用默认术语组。"""
    groups = DEFAULT_TERM_GROUPS if term_groups is None else term_groups
    findings = check_term_groups(sources, groups)
    findings += check_numeric_precision(sources)
    findings += check_length_units(sources)
    return findings


def parse_term_group(value: str) -> tuple[str, tuple[str, ...]]:
    """解析 --term-group 'NAME=写法1|写法2'；至少两种写法，否则报错。"""
    name, separator, raw_variants = value.partition("=")
    variants = tuple(item.strip() for item in raw_variants.split("|") if item.strip())
    if not separator or not name.strip() or len(variants) < 2:
        raise ValueError("术语组格式必须为 NAME=写法1|写法2，且至少两种写法")
    return name.strip(), variants
