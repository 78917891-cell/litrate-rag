"""pytest 全局夹具。

关键约束：接口层测试（走 TestClient + lifespan 真实装配）默认会打开**真实的**
data/ 目录，把测试项目写进开发库。CI 反复跑就会累积脏数据。

这里通过 conftest 把 Settings 指向独立的临时目录，并清掉 lru_cache，
让每个测试会话都跑在自己的沙箱里——真实 data/ 一个字节都不动。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# 必须在任何 app.* 导入之前设置环境变量：Settings 在实例化时读 env
_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="literag-test-"))
os.environ["APP_ENV"] = "test"
os.environ["DATA_DIR"] = str(_TEST_DATA_DIR)
os.environ["QDRANT_MODE"] = "memory"
os.environ["PDF_PARSER"] = "pymupdf"
os.environ["EMBED_PROVIDER"] = "hash"
os.environ["RERANK_PROVIDER"] = "none"
os.environ["LLM_PROVIDER"] = "stub"


@pytest.fixture(scope="session", autouse=True)
def _isolated_settings():
    """确保整个测试会话共用同一个临时数据目录。"""
    from app.core.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    assert str(settings.DATA_DIR).startswith(str(_TEST_DATA_DIR)), (
        f"测试数据目录未隔离：{settings.DATA_DIR}"
    )
    settings.ensure_dirs()
    yield settings
    # 会话结束清缓存，避免污染同一进程内的后续使用
    get_settings.cache_clear()
