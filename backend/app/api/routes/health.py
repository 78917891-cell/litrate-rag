"""健康检查：存活探针、就绪探针、能力清单（前端据此提示降级状态）。"""
from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.deps import ContainerDep

router = APIRouter(tags=["health"])


@router.get("/health")
def health(response: Response) -> dict:
    return {"status": "ok"}


@router.get("/health/live")
def live() -> dict:
    return {"status": "alive"}


@router.get("/health/ready")
def ready(container: ContainerDep) -> dict:
    checks = {
        "db": _check(lambda: container.papers.list_all() is not None),
        "vector": _check(lambda: container.vector.count() >= 0),
        "embedder": _check(lambda: container.embedder.embed_sync(["ready"])[0][0] is not None),
    }
    ok = all(checks.values())
    return {"status": "ready" if ok else "degraded", "checks": checks}


@router.get("/system/capabilities")
def capabilities(container: ContainerDep) -> dict:
    caps = container.capabilities()
    caps["prompt_version"] = "v1.2"
    caps["bm25_docs"] = container.bm25.count()
    caps["vector_docs"] = container.vector.count()
    return caps


def _check(fn) -> bool:
    try:
        fn()
        return True
    except Exception:  # noqa: BLE001
        return False
