"""万级语料基准工具自身的回归：口径标注 vs 真实来源，不能混。"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SCRIPTS = BACKEND / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fetch_dry_run_does_not_touch_network_or_disk():
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "fetch_large_corpus.py"), "--dry-run"],
        cwd=BACKEND, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "CC BY 4.0" in proc.stdout
    assert "未联网、未写文件" in proc.stdout


def test_fetch_normalize_handles_field_variants():
    fetch = _load("fetch_large_corpus")
    row = fetch.normalize({
        "id": "abc-123", "title": "A Paper", "abstract": "We study adapters.",
        "sections": [{"text": "Method details."}, "Extra text."],
    })
    assert row["doc_id"] == "abc-123"
    assert "adapters" in row["text"] and "Method details." in row["text"]
    assert "Extra text." in row["text"]

    # 没有任何 id 时也必须稳定派生，不能把整条丢掉
    derived = fetch.normalize({"title": "No ID", "summary": "Some abstract."})
    assert len(derived["doc_id"]) == 16


def test_benchmark_marks_synthetic_clearly():
    out = Path(tempfile.mkdtemp(prefix="literag-corpus-check-")) / "report.json"
    proc = subprocess.run(
        [
            sys.executable, str(SCRIPTS / "corpus_benchmark.py"),
            "--synthetic", "200", "--docs", "200", "--queries", "3", "--out", str(out),
        ],
        cwd=BACKEND, capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["schema"] == "literag.corpus_benchmark.v1"
    assert report["source"]["kind"] == "synthetic"
    assert "不得称为真实大语料评测" in report["source"]["warning"]
    assert report["config"]["docs"] == 200
    assert report["indexing"]["documents"] == 200
    assert report["indexing"]["bm25_documents"] == 200
    assert report["retrieval"]["latency_ms"]["p95"] >= 0
    assert "非质量指标" in proc.stdout or "不是质量指标" in proc.stdout


def test_benchmark_survives_duplicate_doc_ids_in_real_data():
    """公开数据集里 id 会重复；基准不能死在主键冲突上，且不能悄悄丢行。"""
    folder = Path(tempfile.mkdtemp(prefix="literag-dup-ids-"))
    corpus = folder / "papers.jsonl"
    rows = [
        {"doc_id": "dup-%02d" % (i % 4), "title": f"Paper {i}",
         "text": f"This is a distinct abstract number {i} about adapters and retrieval."}
        for i in range(12)
    ]
    corpus.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    manifest = corpus.with_name(corpus.name + ".manifest.json")
    manifest.write_text(
        json.dumps({"dataset": "fixture", "license": "CC BY 4.0", "source_kind": "real_public_dataset"}),
        encoding="utf-8",
    )
    out = folder / "report.json"
    proc = subprocess.run(
        [
            sys.executable, str(SCRIPTS / "corpus_benchmark.py"),
            "--corpus", str(corpus), "--queries", "2", "--out", str(out),
        ],
        cwd=BACKEND, capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["source"]["kind"] == "real_public_dataset"
    assert report["indexing"]["documents"] == 12
