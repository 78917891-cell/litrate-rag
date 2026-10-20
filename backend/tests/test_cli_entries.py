"""五个流水线入口模块的防漂移测试。

背景：`backend/` 根目录下的 pdf_parser.py / ingest.py / retrieval.py / generation.py /
main.py 是对外「入口」，真实实现在 `app/` 包里。入口不复制业务逻辑，只做装配与打印。
风险是：入口写的调用签名和 app/ 里的实现悄悄对不上（改了 API 却没人发现入口坏了）。
这几个测试逐一 import 入口模块并检查关键 callable 仍在，能在 CI 里第一时间炸出来。

注：入口模块不在包内，只能按文件路径加载。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]

EXPECTED = {
    "pdf_parser.py": ["parse", "to_dict", "main"],
    "ingest.py": ["ingest_files", "main"],
    "retrieval.py": ["retrieve", "print_result", "main"],
    "generation.py": ["answer", "stream_answer", "main"],
    "main.py": ["print_routes", "main"],
    "runtime.py": ["bootstrap", "rebuild_bm25", "warn_if_degraded"],
}


def _load(filename: str):
    path = BACKEND_DIR / filename
    spec = importlib.util.spec_from_file_location(f"entry_{filename[:-3]}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("filename", sorted(EXPECTED))
def test_entry_module_exists(filename: str):
    assert (BACKEND_DIR / filename).is_file(), f"缺少入口模块 {filename}"


@pytest.mark.parametrize("filename,members", sorted(EXPECTED.items()))
def test_entry_module_exposes_api(filename: str, members: list[str]):
    module = _load(filename)
    for name in members:
        assert hasattr(module, name), f"{filename} 缺少约定成员 {name}"


def test_entry_modules_do_not_duplicate_business_logic():
    """入口必须薄：真正的实现在 app/ 包里，入口只是装配并调用它。

    判断方式：入口源码必须 import app.* 中的实现，而不是自己重写一套。
    """
    for filename in ("pdf_parser.py", "ingest.py", "retrieval.py", "generation.py", "main.py"):
        src = (BACKEND_DIR / filename).read_text(encoding="utf-8")
        assert "from app." in src or "import app." in src, f"{filename} 未复用 app/ 下的实现"


def test_warn_if_degraded_only_triggers_on_unexpected_memory_mode():
    """QDRANT_MODE=memory 时不告警（本来就是内存模式），local/server 却拿到 memory 才告警。"""
    runtime = _load("runtime.py")

    class _FakeStore:
        name = "memory"

    class _FakeContainer:
        vector = _FakeStore()

    class _S:
        QDRANT_MODE = "memory"

    assert runtime.warn_if_degraded(_S(), _FakeContainer()) is False

    _S.QDRANT_MODE = "local"
    assert runtime.warn_if_degraded(_S(), _FakeContainer()) is True
