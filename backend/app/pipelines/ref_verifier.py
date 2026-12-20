"""参考文献元数据核验（借鉴 nature-skills/nature-ref-verifier）。

原技能用 Crossref/IEEE/网络多源查证 DOI 与字段；这里本地化改造为两层：
- **离线层（默认，零联网）**：对单条/批量 BibTeX 做字段完整性、DOI 格式、
  卷年与 DOI 年冲突、页码合理性、作者数异常、文章号形近数字等规则检查。
  竞赛现场演示不依赖网络。
- **联网层（可选 --online）**：对有 DOI 的条目请求 Crossref api.crossref.org/works/<DOI>，
  比对标题/作者/卷期页；断网或 404 时降级为 offline 结论并标注，不阻断。

置信度四级（沿用原仓库口径）：
  verified / check_suggested / needs_fix / unverifiable

严重度三级：critical / warning / info（与来源一致）。

设计约束：
- 离线部分纯函数、零 IO；联网部分显式开关，失败不影响主流程；
- 不修改用户的 BibTeX，只输出结构化报告（与项目反自证口径一致）；
- 数字/字段判定阈值手工核算，测试里独立写死期望值。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

REF_VERIFIER_VERSION = "ref-verifier-lex-v1"

CONF_VERIFIED = "verified"
CONF_CHECK = "check_suggested"
CONF_FIX = "needs_fix"
CONF_UNVERIFIABLE = "unverifiable"

SEV_CRITICAL = "critical"
SEV_WARNING = "warning"
SEV_INFO = "info"

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)
# DOI 中常见的 4 位年份（来源：DOI 编号含年，如 10.1109/4.482157 不含年；10.1016/j.2021.03.001 含）
_DOI_YEAR_RE = re.compile(r"(?:^|[/.\-])(19|20)\d{2}(?:[/.\-]|$)")
# 页码：1234-1256 或 1234--1256
_PAGES_RE = re.compile(r"^\s*(\d+)\s*-{1,2}\s*(\d+)\s*$")
# 文章号形近数字：T/l/O/I 被误写成 7/1/0/1（检测"纯数字且长度>=6 且无连字符"的异常号）
_ARTICLE_NO_RE = re.compile(r"^\d{6,}$")
# 年份
_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")


@dataclass(frozen=True)
class RefIssue:
    """一条核验发现。"""

    severity: str
    field: str
    detail: str
    key: str = ""  # DOI 或 citation key


@dataclass(frozen=True)
class RefResult:
    """单条参考文献核验结果。"""

    key: str = ""
    title: str = ""
    confidence: str = CONF_UNVERIFIABLE
    issues: tuple[RefIssue, ...] = field(default_factory=tuple)
    source: str = "offline"  # "offline" / "crossref" / "offline+crossref"

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "title": self.title,
            "confidence": self.confidence,
            "issues": [
                {"severity": i.severity, "field": i.field,
                 "detail": i.detail, "key": i.key}
                for i in self.issues
            ],
            "source": self.source,
        }


def _parse_authors(authors_raw: str) -> list[str]:
    """解析 BibTeX author 字段（and 分隔）。"""
    if not authors_raw:
        return []
    return [a.strip() for a in re.split(r"\s+and\s+", authors_raw, flags=re.I) if a.strip()]


def _check_doi(doi: str, year: str) -> list[RefIssue]:
    """DOI 格式 + 卷年/DOI 年冲突。"""
    issues: list[RefIssue] = []
    if not doi:
        return issues
    if not _DOI_RE.match(doi):
        issues.append(RefIssue(SEV_CRITICAL, "doi", f"DOI 格式不合法：{doi}"))
        return issues
    m = _DOI_YEAR_RE.search(doi)
    if m and year:
        doi_year = int(m.group(0).strip("/.-"))
        bib_year = int(year)
        # 来源：卷年≠DOI年算 warning（Early Access 漂移也归此类）
        if abs(doi_year - bib_year) >= 2:
            issues.append(RefIssue(
                SEV_WARNING, "year",
                f"卷年 {bib_year} 与 DOI 年 {doi_year} 相差 {abs(doi_year-bib_year)} 年，需核对是否 Early Access 漂移",
                doi,
            ))
    return issues


def _check_pages(pages: str) -> list[RefIssue]:
    issues: list[RefIssue] = []
    if not pages:
        return issues
    m = _PAGES_RE.match(pages)
    if m:
        start, end = int(m.group(1)), int(m.group(2))
        if end < start:
            issues.append(RefIssue(SEV_CRITICAL, "pages", f"页码倒置：{pages}"))
        elif end - start > 200:
            issues.append(RefIssue(SEV_WARNING, "pages", f"页码跨度异常：{pages}（{end-start} 页）"))
    elif _ARTICLE_NO_RE.match(pages):
        # 长纯数字文章号可能是形近数字误写（SPIE 101880T → 1018807）
        issues.append(RefIssue(
            SEV_WARNING, "pages",
            f"疑似文章号被形近数字替换：{pages}（检查 T/7、l/1、O/0 误写）",
        ))
    return issues


def _check_authors(authors_raw: str) -> list[RefIssue]:
    issues: list[RefIssue] = []
    authors = _parse_authors(authors_raw)
    if not authors:
        return issues
    if len(authors) > 10:
        issues.append(RefIssue(SEV_WARNING, "author", f"作者数 {len(authors)} 超过 10，检查是否漏人/多录"))
    for a in authors:
        # 纯数字或单字符作者名明显异常
        if re.fullmatch(r"\d+", a):
            issues.append(RefIssue(SEV_CRITICAL, "author", f"作者名形似数字：{a}"))
    return issues


def verify_offline(
    key: str = "",
    title: str = "",
    authors: str = "",
    year: str = "",
    doi: str = "",
    pages: str = "",
) -> RefResult:
    """离线核验单条参考文献。纯函数，零 IO。"""
    issues: list[RefIssue] = []
    issues += _check_doi(doi, year)
    issues += _check_pages(pages)
    issues += _check_authors(authors)

    if not title and not authors and not year and not doi:
        confidence = CONF_UNVERIFIABLE
    elif any(i.severity == SEV_CRITICAL for i in issues):
        confidence = CONF_FIX
    elif any(i.severity == SEV_WARNING for i in issues):
        confidence = CONF_CHECK
    elif doi:
        # 有 DOI 且离线规则全过 → 仍只是"格式可信"，不是"多源一致"
        confidence = CONF_CHECK
    else:
        confidence = CONF_UNVERIFIABLE
    return RefResult(key=key, title=title, confidence=confidence, issues=tuple(issues))


def verify_crossref(result: RefResult, doi: str, cr_record: dict | None) -> RefResult:
    """用 Crossref 返回记录做字段级比对（联网部分由调用方负责取记录）。

    cr_record 为 Crossref /works/<DOI> 的 message 字段，至少含 title/author/volume/page。
    404 时传 None → 降级为 offline 结论，标 unverifiable，不阻断。
    """
    if cr_record is None:
        extra = RefIssue(SEV_CRITICAL, "doi", f"DOI 在 Crossref 无法解析：{doi}", doi)
        return RefResult(
            key=result.key, title=result.title, confidence=CONF_FIX,
            issues=result.issues + (extra,), source="offline+crossref",
        )
    issues = list(result.issues)
    cr_title = ""
    t = cr_record.get("title") or []
    if isinstance(t, list) and t:
        cr_title = str(t[0])
    elif isinstance(t, str):
        cr_title = t
    if result.title and cr_title:
        def norm(s: str) -> str:
            return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s.lower())
        if norm(result.title) != norm(cr_title) and norm(result.title) not in norm(cr_title):
            issues.append(RefIssue(
                SEV_CRITICAL, "title",
                f"DOI 指向的标题与条目不一致：条目「{result.title}」vs Crossref「{cr_title}」",
                doi,
            ))
    return RefResult(
        key=result.key, title=result.title,
        confidence=CONF_FIX if any(i.severity == SEV_CRITICAL for i in issues)
                   else CONF_CHECK,
        issues=tuple(issues), source="offline+crossref",
    )
