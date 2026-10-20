"""DATA_DIR 空值解析回归测试。

坑的真实形态：`.env.example` 里写着 `DATA_DIR=`（教用户留空用默认值），
pydantic 把空串解析成 Path("")，而 Path("") == Path(".")，str() 出来是 "."。
只判空串的兜底逻辑会失效 → 数据静默落到「当前工作目录」：
在 backend/ 下直跑 `python scripts/evaluate.py` 时，数据写到 backend/data/，
与 uvicorn 启动时用的仓库根 data/ 分裂，评测报「论文不在库中」但看不出为什么。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import REPO_ROOT, Settings


def test_empty_data_dir_falls_back_to_repo_root():
    s = Settings(DATA_DIR="")
    assert str(s.DATA_DIR) == str(REPO_ROOT / "data"), "空串必须回退到仓库根 data/"


def test_dot_data_dir_falls_back_to_repo_root():
    """Path('') 会被规范化成 '.'，这一支是实际踩到的坑。"""
    s = Settings(DATA_DIR=".")
    assert str(s.DATA_DIR) == str(REPO_ROOT / "data")


def test_explicit_data_dir_is_preserved():
    """用户显式给的路径必须原样保留，不能被兜底逻辑吃掉。"""
    target = Path("D:/tmp/literag-data")
    s = Settings(DATA_DIR=target)
    assert s.DATA_DIR == target


def test_derived_paths_follow_data_dir():
    s = Settings(DATA_DIR=Path("D:/tmp/x"))
    assert s.db_path.parts[-2:] == ("x", "literag.db")
    assert s.asset_dir.parts[-2:] == ("storage", "assets")


@pytest.mark.parametrize("raw", ["", ".", "  "])
def test_env_like_blank_variants_never_resolve_to_cwd(raw: str):
    for candidate in (raw,):
        s = Settings(DATA_DIR=Path(candidate) if candidate.strip() else "")
        assert s.DATA_DIR != Path("."), "DATA_DIR 绝不能退化成当前工作目录"
