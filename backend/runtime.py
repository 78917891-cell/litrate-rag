"""五个流水管线脚共用的启动助手。

为什么要有这个文件：本目录下的 pdf_parser.py / ingest.py / retrieval.py /
generation.py / main.py 是「入口」，真正的实现都在 app/ 包里。入口只负责
装配环境（读 .env 建配置 / 造容器）并把结果打印出来，避免把同一份逻辑复制两份
导致日后漂移。

用法约定（均在 backend/ 目录执行）：
    python pdf_parser.py ../data/samples/msva.pdf
    python ingest.py ../data/samples/msva.pdf
    python retrieval.py "这篇论文的核心创新点是什么？"
    python generation.py "Figure 3 在论证什么？" --stream
    python main.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# 允许 `python xxx.py` 直跑（把 backend/ 加入模块搜索路径）
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def bootstrap(log_level: str = "ERROR"):
    """读 .env → 建配置 → 建日志 → 建依赖容器。返回 (settings, container)。"""
    from app.core.config import get_settings, load_env_file
    from app.core.logging import setup_logging
    from app.services.container import build_container

    load_env_file()
    settings = get_settings()
    settings.ensure_dirs()
    setup_logging(log_level, json_output=False)
    return settings, build_container(settings)


def rebuild_bm25(container) -> None:
    """BM25 是内存索引，进程启动后需从 SQLite 重建；向量库是持久的，不需要。"""
    from app.services.container import rebuild_bm25 as _rebuild

    _rebuild(container)


def warn_if_degraded(settings, container) -> bool:
    """配置要求用本地向量库却拿到内存实现 → 必定是别的进程占着存储锁。

    这条必须显式说：静默降级会让本次入库写进一个「进程结束即消失」的空库，
    现象是「入库显示成功，下次查询却什么都找不到」，极难排查。
    返回 True 表示发生了降级。
    """
    if settings.QDRANT_MODE != "memory" and container.vector.name == "memory":
        print(
            "⚠ 向量库降级为内存模式（Qdrant 本地存储目录被其他进程占用）。\n"
            "  本次写入不会持久化！请先停掉正在运行的服务再执行：\n"
            "    停止 uvicorn / 其他 Python 服务进程后重试\n",
            file=sys.stderr,
        )
        return True
    return False


def die(msg: str, code: int = 2) -> "NoReturn":  # type: ignore[valid-type]
    from typing import NoReturn

    print(f"✗ {msg}", file=sys.stderr)
    raise SystemExit(code)


__all__ = ["BACKEND_DIR", "bootstrap", "rebuild_bm25", "warn_if_degraded", "die"]
