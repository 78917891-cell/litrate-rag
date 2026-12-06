"""评测报告与 Prompt 日志的文档读取接口。

为什么放在后端读：前端不该硬编码评估数字（一旦重跑评测，前端就和报告不一致了）。
这里直接返回 docs/ 下的原始 Markdown，前端用同一套 Markdown 渲染器展示，做到
「报告里写什么，页面上就是什么」。

安全约束：只允许读取白名单内的文件，禁止路径拼接读取任意文件。
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Query

from app.core.errors import NotFoundError

router = APIRouter(prefix="/docs", tags=["docs"])

# 白名单：key 是前端用的短 id，value 是相对仓库根的真实路径
DOC_FILES: dict[str, str] = {
    "eval-report": "docs/EVAL_REPORT.md",
    "prompt-log": "docs/PROMPT_LOG.md",
    "step-checklist": "docs/STEP_CHECKLIST.md",
    "git-conventions": "docs/GIT_CONVENTIONS.md",
    "demo-script": "docs/DEMO_SCRIPT.md",
    "proposal": "docs/申报文档.md",
}


def _repo_root() -> Path:
    # backend/app/api/routes/docs_report.py → 上溯到仓库根
    return Path(__file__).resolve().parents[4]


@router.get("/{doc_id}")
def read_doc(doc_id: str) -> dict:
    """返回白名单文档的原始 Markdown。"""
    rel = DOC_FILES.get(doc_id)
    if rel is None:
        raise NotFoundError(f"未登记的文档：{doc_id}", details={"allowed": sorted(DOC_FILES)})

    path = _repo_root() / rel
    if not path.is_file():
        raise NotFoundError("文档文件不存在，可能尚未生成", details={"path": rel})

    text = path.read_text(encoding="utf-8")
    stat = path.stat()
    return {
        "doc_id": doc_id,
        "path": rel,
        "content": text,
        "size": stat.st_size,
        "updated_at": int(stat.st_mtime),
        "lines": text.count("\n") + 1,
    }


@router.get("")
def list_docs() -> list[dict]:
    """列出可读文档及其是否存在、更新时间（页面顶栏用来显示"报告生成于…"）。"""
    root = _repo_root()
    out: list[dict] = []
    for doc_id, rel in sorted(DOC_FILES.items()):
        path = root / rel
        exists = path.is_file()
        out.append(
            {
                "doc_id": doc_id,
                "path": rel,
                "exists": exists,
                "size": path.stat().st_size if exists else 0,
                "updated_at": int(path.stat().st_mtime) if exists else 0,
            }
        )
    return out


@router.get("/{doc_id}/exists")
def doc_exists(doc_id: str, _: str = Query("", description="占位参数，保持路径形状")) -> dict:
    rel = DOC_FILES.get(doc_id)
    if rel is None:
        raise NotFoundError(f"未登记的文档：{doc_id}")
    return {"doc_id": doc_id, "exists": (_repo_root() / rel).is_file()}
