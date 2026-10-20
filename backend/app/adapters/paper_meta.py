"""学术元数据抽取：从论文首页文本里保守识别 作者 / 年份 / 发表 venue。

设计原则（学术场景，宁缺毋滥）：
- 只认「高置信」模式：知名会议/期刊缩写、arXiv 标识、规范的作者行；
- 抽不到就返回空串，由上层决定是否保留文件级元数据，绝不编造；
- 纯函数、无 IO，方便单测。
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 发表 venue：覆盖 CV/ML/NLP 常见顶会顶刊与预印本平台
# 顺序即优先级：越具体的放前面（如 "ACM MM" 要先于裸 "ACM"）
# ---------------------------------------------------------------------------
_VENUE_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bIEEE\s*/?\s*CVF\s+Conference\s+on\s+Computer\s+Vision\s+and\s+Pattern\s+Recognition\b|\bCVPR\b", re.I), "CVPR"),
    (re.compile(r"\bIEEE\s*/?\s*CVF\s+International\s+Conference\s+on\s+Computer\s+Vision\b|\bICCV\b", re.I), "ICCV"),
    (re.compile(r"\bEuropean\s+Conference\s+on\s+Computer\s+Vision\b|\bECCV\b", re.I), "ECCV"),
    (re.compile(r"\bConference\s+on\s+Neural\s+Information\s+Processing\s+Systems\b|\bNeurIPS\b|\bNIPS\b", re.I), "NeurIPS"),
    (re.compile(r"\bInternational\s+Conference\s+on\s+Machine\s+Learning\b|\bICML\b", re.I), "ICML"),
    (re.compile(r"\bInternational\s+Conference\s+on\s+Learning\s+Representations\b|\bICLR\b", re.I), "ICLR"),
    (re.compile(r"\bAAAI\s+Conference\s+on\s+Artificial\s+Intelligence\b|\bAAAI\b", re.I), "AAAI"),
    (re.compile(r"\bInternational\s+Joint\s+Conference\s+on\s+Artificial\s+Intelligence\b|\bIJCAI\b", re.I), "IJCAI"),
    (re.compile(r"\bAnnual\s+Meeting\s+of\s+the\s+Association\s+for\s+Computational\s+Linguistics\b|\bACL\b", re.I), "ACL"),
    (re.compile(r"\bConference\s+on\s+Empirical\s+Methods\s+in\s+Natural\s+Language\s+Processing\b|\bEMNLP\b", re.I), "EMNLP"),
    (re.compile(r"\bNorth\s+American\s+Chapter\s+of\s+the\s+ACL\b|\bNAACL\b", re.I), "NAACL"),
    (re.compile(r"\bACM\s+SIGKDD\b|\bKnowledge\s+Discovery\s+and\s+Data\s+Mining\b|\bKDD\b", re.I), "KDD"),
    (re.compile(r"\bThe\s+Web\s+Conference\b|\bWWW\b", re.I), "WWW"),
    (re.compile(r"\bACM\s+Multimedia\b|\bACM\s*MM\b", re.I), "ACM MM"),
    (re.compile(r"\bSpecial\s+Interest\s+Group\s+on\s+Computer\s+Graphics\b|\bSIGGRAPH\b", re.I), "SIGGRAPH"),
    (re.compile(r"\bInternational\s+Conference\s+on\s+Pattern\s+Recognition\b|\bICPR\b", re.I), "ICPR"),
    (re.compile(r"\bBritish\s+Machine\s+Vision\s+Conference\b|\bBMVC\b", re.I), "BMVC"),
    (re.compile(r"\bWinter\s+Conference\s+on\s+Applications\s+of\s+Computer\s+Vision\b|\bWACV\b", re.I), "WACV"),
    (re.compile(r"\bMedical\s+Image\s+Computing\s+and\s+Computer\s+Assisted\s+Intervention\b|\bMICCAI\b", re.I), "MICCAI"),
    (re.compile(r"\bInternational\s+Conference\s+on\s+Acoustics\b|\bICASSP\b", re.I), "ICASSP"),
    (re.compile(r"\bConference\s+of\s+the\s+International\s+Speech\s+Communication\s+Association\b|\bINTERSPEECH\b", re.I), "INTERSPEECH"),
    (re.compile(r"\bTransactions\s+on\s+Pattern\s+Analysis\s+and\s+Machine\s+Intelligence\b|\bTPAMI\b", re.I), "TPAMI"),
    (re.compile(r"\bInternational\s+Journal\s+of\s+Computer\s+Vision\b|\bIJCV\b", re.I), "IJCV"),
    (re.compile(r"\bTransactions\s+on\s+Image\s+Processing\b|\bTIP\b", re.I), "TIP"),
    (re.compile(r"\bTransactions\s+on\s+Multimedia\b|\bTMM\b", re.I), "TMM"),
    (re.compile(r"\bConference\s+on\s+Language\s+Modeling\b|\bCOLM\b", re.I), "COLM"),
    (re.compile(r"\barXiv\b", re.I), "arXiv"),
]

_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
# arXiv 标识：arXiv:2403.12345 / arXiv preprint 2403.12345
_ARXIV_ID_RE = re.compile(r"\barXiv\s*:?\s*(\d{2})(\d{2})\.", re.I)
_ABSTRACT_RE = re.compile(r"^\s*(abstract|摘要)\b", re.I)
# 参考文献条目行（"[12] Author et al. 2015."），找年份时跳过，避免采信旧文献
_REF_LINE_RE = re.compile(r"^\s*\[\d+\]")


def guess_venue(text: str) -> str:
    """识别发表 venue，返回规范缩写（如 CVPR / NeurIPS / arXiv）。"""
    for pattern, name in _VENUE_RULES:
        if pattern.search(text or ""):
            return name
    return ""


def guess_year(text: str) -> str:
    """从首页文本找发表年份。

    优先取「顶部区域」（前 15 行）出现的年份——论文首页的年份几乎都在
    标题/作者/venue 行附近；参考文献条目（[12] ... 2015.）与底部页脚
    里出现的旧年份不该采信。
    """
    lines = [l for l in (text or "").splitlines() if l.strip()]
    for line in lines[:15]:
        if _REF_LINE_RE.match(line):
            continue
        m = _YEAR_RE.search(line)
        if m:
            year = int(m.group(0))
            if 1990 <= year <= 2100:
                return m.group(0)
    return ""


def guess_authors(text: str, title: str = "") -> str:
    """保守识别作者行。

    策略：定位标题行之后、Abstract 之前的第一个「像人名列表」的短行
    （含逗号或 and 连接、不含数字/邮箱/URL）。匹配不到就返回空串。
    """
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return ""

    start = 0
    if title:
        head = title.strip()[:40].lower()
        for i, line in enumerate(lines[:15]):
            if head and head in line.lower():
                start = i + 1
                break

    for line in lines[start : start + 6]:
        if _ABSTRACT_RE.match(line):
            break
        if "@" in line or "http" in line.lower() or re.search(r"\d", line):
            continue
        if len(line) > 200:
            continue
        looks_like_names = (
            "," in line or re.search(r"\band\b", line, re.I)
        ) and re.search(r"[A-Za-z\u4e00-\u9fff]", line)
        if looks_like_names:
            return re.sub(r"\s+", " ", line).strip(" ,;")[:300]
    return ""


def extract_paper_meta(first_page_text: str, title: str = "") -> dict[str, str]:
    """汇总抽取首页元数据：{"authors": …, "year": …, "venue": …}。"""
    text = first_page_text or ""
    venue = guess_venue(text)
    year = guess_year(text)
    if venue == "arXiv" and not year:
        # arXiv:2403.12345 → 2024
        m = _ARXIV_ID_RE.search(text)
        if m:
            year = f"20{m.group(1)}"
    return {
        "authors": guess_authors(text, title),
        "year": year,
        "venue": venue,
    }


__all__ = ["extract_paper_meta", "guess_authors", "guess_venue", "guess_year"]
