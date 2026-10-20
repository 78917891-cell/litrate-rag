"""术语词典路由：领域名词 / 缩写 / 数学符号释义。

为什么单独做这一层：研究生读外文论文最卡的地方往往不是句子结构，
而是满屏的缩写和符号（ViT / mIoU / FLOPs / α / ⊙）。
系统既然已经解析出了全文，就应该顺手把术语表建出来。

实现上刻意用纯规则抽取（不调模型）：降级模式下同样可用，
也不会因为模型不可用就让术语面板变成空壳。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ContainerDep
from app.pipelines.chunking import SYMBOL_NAMES, _symbol_glossary
from app.pipelines.lexicon import QUERY_LEXICON, extract_acronyms
from app.schemas.glossary import GlossaryOut, PaperGlossaryOut, TermEntry

router = APIRouter(prefix="/glossary", tags=["glossary"])


@router.get("", response_model=GlossaryOut)
def get_glossary() -> GlossaryOut:
    """返回全局中英查询扩展词典。"""
    return GlossaryOut(total=len(QUERY_LEXICON), entries=dict(QUERY_LEXICON))


@router.get("/paper/{paper_id}", response_model=PaperGlossaryOut)
def get_paper_glossary(paper_id: str, container: ContainerDep) -> PaperGlossaryOut:
    """抽取单篇论文的缩写定义与公式符号释义。"""
    papers = container.papers
    try:
        paper = papers.get(paper_id)
    except Exception:  # noqa: BLE001 - 论文不存在由下面统一处理
        paper = None
    if paper is None:
        return PaperGlossaryOut(paper_id=paper_id, degraded=True)

    # 摘要通常缩写定义最密集，正文补充裸用缩写
    parts: list[str] = []
    if getattr(paper, "abstract", ""):
        parts.append(paper.abstract)
    try:
        for chunk in papers.list_chunks(paper_id, role="child"):
            parts.append(chunk.text or "")
    except Exception:  # noqa: BLE001 - 正文缺失不应让术语接口失败
        pass

    acronyms = extract_acronyms("\n".join(parts))
    symbols = _symbol_glossary("\n".join(parts))
    return PaperGlossaryOut(
        paper_id=paper_id,
        paper_title=getattr(paper, "title", "") or "",
        acronyms=[TermEntry(**a) for a in acronyms],
        symbols=symbols,
        degraded=False,
    )


@router.get("/symbols")
def list_symbols() -> dict:
    """符号名字典（用于前端悬浮释义兜底）。"""
    return {"symbols": SYMBOL_NAMES}
