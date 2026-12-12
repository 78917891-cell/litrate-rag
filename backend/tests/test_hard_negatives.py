"""难负例挖掘的纯逻辑：期望定位器判定与难例选择。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from app.domain.entities import Chunk, ElementType

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mine_hard_negatives.py"


@pytest.fixture(scope="module")
def miner():
    spec = importlib.util.spec_from_file_location("mine_hard_negatives", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_is_positive_requires_all_keywords_and_matching_page(miner):
    chunk = Chunk(
        chunk_id="c1", paper_id="p1", page=2,
        text="The method uses high-resolution features and a scale-aware adapter.",
        element_type=ElementType.text,
    )
    ok = [{"element_type": "text", "page": 2, "keywords": ["high-resolution", "adapter"]}]
    bad_page = [{"element_type": "text", "page": 3, "keywords": ["high-resolution"]}]
    bad_kw = [{"element_type": "text", "page": 2, "keywords": ["high-resolution", "missing"]}]
    assert miner._is_positive(chunk, ok, "Multi-Scale Vision Adapter") is True
    assert miner._is_positive(chunk, bad_page, "Multi-Scale") is False
    assert miner._is_positive(chunk, bad_kw, "Multi-Scale") is False


def test_hard_negative_indices_prefers_candidates_above_positive(miner):
    flags = [False, False, True, False]
    assert miner.hard_negative_indices(flags, 10) == ([0, 1], "ranked_above_positive")


def test_hard_negative_indices_without_positive_uses_head(miner):
    assert miner.hard_negative_indices([False] * 6, 3) == ([0, 1, 2], "no_positive_found")


def test_hard_negative_indices_empty(miner):
    assert miner.hard_negative_indices([], 5) == ([], "no_candidates")
