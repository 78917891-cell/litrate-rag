"""导出稿件守卫（manuscript guard）。

面向 Literag 导出的 Markdown / Word / LaTeX 研读笔记，在换算成最终文件前做一轮
纯规则结构检查：引用悬空、公式定界符、序列化命令、环境括号、冲突标记、占位符、
BibTeX cite key 与 Nature 写作规范。

与 `citation_check` / `claim_check` 的分工：
- 那两个检查「证据与主张」是否对得上；
- 本模块检查「导出稿件本身」有没有会被渲染器或评委一眼看穿的结构硬伤。

规则版（`manuscript-guard-lex-v1`）：
- 不替代 LaTeX 编译，也不是论文润色；
- 只报 error / warning，不改写原文；
- error 返回退出码 1，warning 只提示（与 `latex_guard.py` 口径一致）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.pipelines.nature_writing import check_numeric_precision, check_overclaim

MANUSCRIPT_GUARD_VERSION = "manuscript-guard-lex-v1"

SEV_ERROR = "error"
SEV_WARNING = "warning"

_ANCHOR_RE = re.compile(r"\[E?(\d{1,2})\]")
_SERIALIZED_RE = re.compile(
    r"(?m)^\s*\\\\(?:documentclass|usepackage|RequirePackage|begin|end|section|"
    r"subsection|title|author|date|maketitle)\b"
)
_ENV_RE = re.compile(r"\\(begin|end)\{([^{}]+)\}")
_LABEL_RE = re.compile(r"\\label\{([^{}]+)\}")
_REF_RE = re.compile(r"\\(?:ref|autoref|cref|Cref|eqref)\{([^{}]+)\}")
_CITE_RE = re.compile(r"\\cite\w*\*?(?:\[[^\]]*\]){0,2}\{([^{}]+)\}")
_PLACEHOLDER_RE = re.compile(
    r"\[NEED DATA:[^\]]*\]|\[NEED CITATION:[^\]]*\]|\bTODO\b|\bFIXME\b", re.I
)
_MERGE_MARKERS = ("<<<<<<<", "=======", ">>>>>>>")
_MATH_TABLE_ENVS = {
    "align", "align*", "array", "tabular", "tabularx", "matrix",
    "pmatrix", "bmatrix", "cases", "split", "equation", "equation*",
}


@dataclass(frozen=True)
class GuardFinding:
    severity: str
    check: str
    message: str
    line: int | None = None

    def to_dict(self) -> dict:
        return {"severity": self.severity, "check": self.check,
                "message": self.message, "line": self.line}


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _check_dangling_citations(text: str, evidence_refs: set[str]) -> list[GuardFinding]:
    known = {str(x).lstrip("[").rstrip("]") for x in evidence_refs}
    known = {x if x.startswith("E") else f"E{x}" for x in known}
    found: dict[str, int] = {}
    for match in _ANCHOR_RE.finditer(text):
        ref = f"E{match.group(1)}"
        found.setdefault(ref, _line_of(text, match.start()))
    return [
        GuardFinding(SEV_ERROR, "dangling_citation",
                     f"引用锚点 [{ref}] 不在证据编号清单中", line)
        for ref, line in sorted(found.items()) if ref not in known
    ]


def _check_math_delimiters(text: str) -> list[GuardFinding]:
    findings: list[GuardFinding] = []
    display = text.count("$$")
    if display % 2:
        findings.append(GuardFinding(SEV_ERROR, "math_delimiter",
                                     "$$ 显示公式定界符未成对闭合"))
    body = text.replace("$$", "\n")
    inline = len(re.findall(r"(?<!\\)\$", body))
    if inline % 2:
        findings.append(GuardFinding(SEV_ERROR, "math_delimiter",
                                     "$ 行内公式定界符未成对闭合"))
    return findings


def _check_latex_structure(text: str, bib_keys: set[str] | None) -> list[GuardFinding]:
    findings: list[GuardFinding] = []
    for match in _SERIALIZED_RE.finditer(text):
        findings.append(GuardFinding(
            SEV_ERROR, "serialized_command",
            "检测到双反斜杠开头的序列化 LaTeX 命令，应恢复为单反斜杠",
            _line_of(text, match.start()),
        ))
    for marker in _MERGE_MARKERS:
        index = text.find(marker)
        if index >= 0:
            findings.append(GuardFinding(SEV_ERROR, "merge_marker",
                                         f"残留冲突标记 {marker}", _line_of(text, index)))

    stack: list[tuple[str, int]] = []
    active_by_line: dict[int, set[str]] = {}
    for match in _ENV_RE.finditer(text):
        action, env = match.group(1), match.group(2)
        line = _line_of(text, match.start())
        if action == "begin":
            stack.append((env, line))
        elif stack:
            last_env, last_line = stack.pop()
            if last_env != env:
                findings.append(GuardFinding(
                    SEV_ERROR, "latex_env",
                    f"\\end{{{env}}} 与第 {last_line} 行的 \\begin{{{last_env}}} 不匹配", line,
                ))
        else:
            findings.append(GuardFinding(SEV_ERROR, "latex_env",
                                         f"\\end{{{env}}} 没有对应的 \\begin", line))
        active_by_line[line] = {name for name, _ in stack}
    for env, line in stack[-10:]:
        findings.append(GuardFinding(SEV_ERROR, "latex_env",
                                     f"\\begin{{{env}}} 未闭合", line))

    labels: dict[str, int] = {}
    for match in _LABEL_RE.finditer(text):
        key, line = match.group(1), _line_of(text, match.start())
        if key in labels:
            findings.append(GuardFinding(SEV_ERROR, "label",
                                         f"重复标签 `{key}`（首次在第 {labels[key]} 行）", line))
        else:
            labels[key] = line
    for match in _REF_RE.finditer(text):
        line = _line_of(text, match.start())
        for key in [k.strip() for k in match.group(1).split(",") if k.strip()]:
            if key not in labels:
                findings.append(GuardFinding(SEV_WARNING, "reference",
                                             f"引用 `{key}` 没有对应 \\label", line))
    if bib_keys is not None:
        for match in _CITE_RE.finditer(text):
            line = _line_of(text, match.start())
            for key in [k.strip() for k in match.group(1).split(",") if k.strip()]:
                if key not in bib_keys:
                    findings.append(GuardFinding(SEV_ERROR, "bib_citation",
                                                 f"\\cite{{{key}}} 不在 BibTeX 键清单中", line))

    for number, raw_line in enumerate(text.splitlines(), start=1):
        for match in _PLACEHOLDER_RE.finditer(raw_line):
            findings.append(GuardFinding(SEV_WARNING, "placeholder",
                                         f"残留占位符 {match.group(0)}", number))
        if "&" in raw_line and r"\&" not in raw_line and not active_by_line.get(number, set()).intersection(_MATH_TABLE_ENVS):
            findings.append(GuardFinding(SEV_WARNING, "special_char",
                                         "表格/数学环境外的 `&` 未转义", number))
    return findings


def run_guards(
    text: str,
    *,
    evidence_refs: set[str] | None = None,
    bib_keys: set[str] | None = None,
) -> list[GuardFinding]:
    """对导出稿件运行全部守卫；纯函数、无 IO。"""
    text = text or ""
    findings: list[GuardFinding] = []
    if evidence_refs is not None:
        findings.extend(_check_dangling_citations(text, set(evidence_refs)))
    findings.extend(_check_math_delimiters(text))
    findings.extend(_check_latex_structure(text, bib_keys))
    for item in check_overclaim(text):
        findings.append(GuardFinding(SEV_WARNING, "overclaim", item.detail, None))
    for item in check_numeric_precision(text):
        findings.append(GuardFinding(SEV_WARNING, "numeric_precision", item.detail, None))
    return findings


def render_markdown(findings: list[GuardFinding]) -> str:
    errors = sum(1 for f in findings if f.severity == SEV_ERROR)
    warnings = len(findings) - errors
    lines = [
        "# 导出稿件守卫报告",
        "",
        f"- 版本：`{MANUSCRIPT_GUARD_VERSION}`",
        f"- Errors: {errors}；Warnings: {warnings}",
        "",
    ]
    if not findings:
        lines.append("无守卫问题。")
        lines.append("")
        return "\n".join(lines)
    lines.extend(["| Severity | Check | Line | Message |", "| --- | --- | ---: | --- |"])
    for f in findings:
        lines.append(f"| {f.severity} | `{f.check}` | {f.line or ''} | {f.message.replace('|', chr(92) + '|')} |")
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "MANUSCRIPT_GUARD_VERSION", "SEV_ERROR", "SEV_WARNING",
    "GuardFinding", "render_markdown", "run_guards",
]
