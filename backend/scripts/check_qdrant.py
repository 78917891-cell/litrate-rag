"""检查 Qdrant 是否真的可用（local / server 两种模式）。

用法（仓库根目录或 backend/ 下均可）：
    python backend/scripts/check_qdrant.py
    python backend/scripts/check_qdrant.py --json

退出码：
    0 = 连接成功且集合可读
    1 = 配置为 memory / 连接失败 / 集合不可读
    2 = server 模式但 QDRANT_URL 为空
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.config import load_env_file, reload_settings  # noqa: E402
from app.pipelines.index_manifest import build_index_manifest, compare_manifest  # noqa: E402
from app.repositories.vector_repo import QdrantStore  # noqa: E402


def check() -> tuple[int, dict]:
    load_env_file()
    settings = reload_settings()
    settings.ensure_dirs()

    mode = settings.QDRANT_MODE
    if mode == "memory":
        return 1, {"ok": False, "mode": mode, "reason": "QDRANT_MODE=memory，未启用 Qdrant"}
    if mode == "server" and not settings.QDRANT_URL:
        return 2, {"ok": False, "mode": mode, "reason": "QDRANT_MODE=server 但 QDRANT_URL 为空"}

    try:
        if mode == "server":
            store = QdrantStore(url=settings.QDRANT_URL)
            endpoint = settings.QDRANT_URL
        else:
            store = QdrantStore(path=str(settings.qdrant_path))
            endpoint = str(settings.qdrant_path)

        store.ensure_collection(settings.EMBED_DIM)
        info = store.client.get_collection(store.collection)
        config_check = compare_manifest(
            store.read_manifest(), build_index_manifest(settings, store._read_identity())
        )
        return 0, {
            "ok": True,
            "mode": mode,
            "endpoint": endpoint,
            "collection": store.collection,
            "dim": settings.EMBED_DIM,
            "points": store.count(),
            "status": str(getattr(info, "status", "")),
            "index_config": config_check["status"],
            "config_drift": config_check["changed"],
        }
    except Exception as exc:  # noqa: BLE001 - 检查脚本要给出真实失败原因
        return 1, {"ok": False, "mode": mode, "reason": f"{type(exc).__name__}: {exc}"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查 Literag 的 Qdrant 连接与集合")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出，便于脚本消费")
    args = parser.parse_args(argv)

    code, result = check()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["ok"]:
        print("Qdrant OK")
        print(f"  模式    : {result['mode']}")
        print(f"  端点    : {result['endpoint']}")
        print(f"  集合    : {result['collection']}（dim={result['dim']}）")
        print(f"  文档数  : {result['points']}")
        print(f"  状态    : {result['status']}")
        print(f"  索引配置: {result['index_config']}"
              + (f"（漂移字段：{', '.join(result['config_drift'])}）" if result['config_drift'] else ""))
    else:
        print("Qdrant FAIL")
        print(f"  模式    : {result['mode']}")
        print(f"  原因    : {result['reason']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
