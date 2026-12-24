"""pytest 共享配置：把 backend/ 根目录加入 sys.path，使 `import app.*` 可用。"""
import os
import sys
import time
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """给固定 --basetemp 追加进程级唯一后缀，避免每轮开头批量删除旧目录。

    `pytest.ini` 把 basetemp 固定在 `backend/.pytest-tmp` 以缩短 Windows 路径；
    但 pytest 9 在 `--basetemp` 已存在时会先删除整棵目录，累积超过安全删除阈值
    时会让「用例全过、退出码却是 1」。使用唯一新目录即可完全避免删除操作，
    同时保留短路径与所有测试语义。
    """
    base = getattr(config.option, "basetemp", None)
    if base is not None:
        base_path = Path(str(base))
        suffix = f"{os.getpid()}-{int(time.time() * 1000)}"
        # 仍留在 --basetemp 的同级目录（短路径），且由 .gitignore 忽略
        config.option.basetemp = base_path.parent / f"{base_path.name}-{suffix}"
