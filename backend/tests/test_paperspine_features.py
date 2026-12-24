"""科研证据基础设施测试：支持库 / 导出守卫 / 参考文献清单。

全部为纯函数或 tmp_path 文件测试，不建 container、不联网。
期望值手工独立核算，不引用被测常量。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.pipelines.manuscript_guard import (
    SEV_ERROR,
    SEV_WARNING,
    render_markdown as render_guard,
    run_guards,
)
from app.pipelines.reference_inventory import (
    build_inventory,
    parse_bibtex,
    render_markdown as render_inventory,
)
from app.pipelines.support_bank import (
    SUPPORT_BANK_VERSION,
    build_support_bank,
    render_markdown as render_bank,
    source_identity,
    verify_support_bank,
)

EVIDENCE = [
    "[E1] 《Token Merging for Efficient Dense Prediction》第 3 页｜Figure 1: mIoU comparison on ADE20K. MSVA adds only 2.1M parameters but improves mIoU by 3.5 points.",
    "[E2] 《Token Merging for Efficient Dense Prediction》第 1 页｜Dense prediction tasks require high-resolution detail and large receptive fields.",
]
ANSWER = (
    "MSVA adds only 2.1M parameters but improves mIoU by 3.5 points. [E1] "
    "Dense prediction tasks require high-resolution detail and large receptive fields. [E2] "
    "The method does prove universal gains."
)
DOI = "10.48550/arXiv.2303.04732"
SOURCES = {"E1": f"@inproceedings{{tome{{}}, doi={{{DOI}}}}}", "E2": f"doi:{DOI}"}


# ---------------------------------------------------------------- support bank
def test_source_identity_prioritizes_doi_over_local_key():
    assert source_identity("source:ABC") != source_identity("source:XYZ")
    assert source_identity(f"@inproceedings{{a, doi={{{DOI}}}}}") == source_identity(
        f"@inproceedings{{b, doi={{{DOI}}}}}"
    )
    assert source_identity(f"doi:{DOI}").startswith("doi:10.48550/")
    assert source_identity("arXiv:2303.04732").startswith("arxiv:2303.04732")
    assert source_identity("《Token Merging》 p.3").startswith("text:")


def test_build_support_bank_counts_claims_and_dedups_sources():
    bank = build_support_bank(ANSWER, EVIDENCE, sources=SOURCES)
    assert bank["version"] == SUPPORT_BANK_VERSION
    assert bank["stats"]["claims"] == 3
    assert bank["evidence_ids"] == ["E1", "E2"]
    # 三条主张都指向同一 DOI，唯一来源必须是 1，复用计数为 2
    assert bank["stats"]["unique_sources"] == 1
    assert bank["stats"]["duplicated_source_uses"] == 2
    assert all(row["source_identity"].startswith("doi:10.48550/") for row in bank["rows"])


def test_support_bank_marks_unsupported_claim_and_snippet_mismatch():
    bank = build_support_bank(
        ANSWER, EVIDENCE, sources=SOURCES,
        citations=[{"ref": "E1", "snippet": "this snippet is not in evidence"}],
    )
    assert bank["stats"]["unsupported"] >= 1
    assert bank["stats"]["snippet_mismatch"] >= 1
    findings = verify_support_bank(bank)
    assert [f for f in findings if f.severity == SEV_ERROR] == []
    assert any(f.code == "unsupported_claim" for f in findings)
    assert any(f.code == "snippet_mismatch" for f in findings)


def test_verify_support_bank_catches_dangling_evidence_and_weak_claim():
    bank = build_support_bank(ANSWER, EVIDENCE, sources=SOURCES)
    assert [f for f in verify_support_bank(bank) if f.severity == SEV_ERROR] == []
    bank["rows"][0]["evidence_id"] = "E99"
    bank["rows"][1]["sentence"] = "短"
    codes = {f.code for f in verify_support_bank(bank) if f.severity == SEV_ERROR}
    assert "dangling_evidence" in codes
    assert "weak_claim" in codes


def test_render_support_bank_markdown_contains_table_and_findings():
    bank = build_support_bank(ANSWER, EVIDENCE, sources=SOURCES)
    md = render_bank(bank, verify_support_bank(bank))
    assert "| Claim | Sentence | Status |" in md
    assert "## 自检发现" in md
    assert "C01" in md


# ---------------------------------------------------------------- manuscript guard
def test_manuscript_guard_clean_text_has_no_errors():
    findings = run_guards("MSVA improves mIoU by 3.5 points. [E1]", evidence_refs={"E1"})
    assert [f for f in findings if f.severity == SEV_ERROR] == []


def test_manuscript_guard_catches_dangling_citation():
    findings = run_guards("结论来自 [E9]。", evidence_refs={"E1", "E2"})
    assert any(f.severity == SEV_ERROR and f.check == "dangling_citation" for f in findings)


def test_manuscript_guard_catches_unbalanced_math_and_serialized_command():
    findings = run_guards("$$x + 1\n\\\\documentclass{article}")
    checks = {f.check for f in findings if f.severity == SEV_ERROR}
    assert "math_delimiter" in checks
    assert "serialized_command" in checks


def test_manuscript_guard_catches_merge_marker_and_env_mismatch():
    findings = run_guards("<<<<<<< HEAD\n\\begin{align} x &= 1\n\\end{equation}")
    checks = {f.check for f in findings if f.severity == SEV_ERROR}
    assert "merge_marker" in checks
    assert "latex_env" in checks


def test_manuscript_guard_checks_bib_keys_and_placeholders():
    findings = run_guards("\\cite{missing_key} TODO: 补数据", bib_keys={"vaswani2017"})
    assert any(f.severity == SEV_ERROR and f.check == "bib_citation" for f in findings)
    assert any(f.severity == SEV_WARNING and f.check == "placeholder" for f in findings)
    md = render_guard(findings)
    assert "Errors: 1；Warnings: 1" in md


def test_manuscript_guard_reuses_overclaim_check():
    findings = run_guards("This method is unprecedented and必然适用于所有场景。")
    assert any(f.check == "overclaim" for f in findings)


# ---------------------------------------------------------------- reference inventory
BIB = """
@inproceedings{vaswani2017,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish and Shazeer, Noam},
  year = {2017},
  booktitle = {NeurIPS},
  doi = {10.48550/arXiv.1706.03762}
}
@inproceedings{attention_alias,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish and Shazeer, Noam},
  year = {2017},
  journal = {NeurIPS},
  doi = {10.48550/arXiv.1706.03762}
}
@misc{broken202x,
  title = {A Broken Entry},
  year = {20xx}
}
"""


def test_parse_bibtex_handles_nested_braces_and_fields():
    entries = parse_bibtex(BIB)
    assert len(entries) == 3
    assert entries[0]["key"] == "vaswani2017"
    assert entries[0]["venue"] == "NeurIPS"
    assert entries[0]["authors"].startswith("Vaswani")


def test_inventory_dedups_by_doi_and_flags_incomplete():
    result = build_inventory(parse_bibtex(BIB))
    assert result["stats"]["input"] == 3
    assert result["stats"]["unique"] == 2
    assert result["stats"]["duplicates"] == 1
    assert result["duplicates"][0]["duplicate_of"] == "REF001"
    assert result["items"][0]["source_id"] == "REF001"
    assert result["items"][1]["missing_fields"] == ["authors", "venue"]
    assert any("年份格式异常" in issue for issue in result["items"][1]["issues"])
    md = render_inventory(result)
    assert "| Source ID | Type | Title |" in md
    assert "## 去重记录" in md


# ---------------------------------------------------------------- CLI smoke
@pytest.mark.parametrize("cmd", ["support-bank", "manuscript-guard", "reference-inventory"])
def test_cli_subcommands_registered(cmd: str):
    proc = subprocess.run(
        [sys.executable, "-m", "app.cli", cmd, "--help"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "usage:" in proc.stdout.lower()


def test_cli_support_bank_and_guard_and_inventory_end_to_end(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    ans = tmp_path / "answer.txt"
    ev = tmp_path / "evidence.txt"
    bib = tmp_path / "refs.bib"
    bank_json = tmp_path / "bank.json"
    ans.write_text(ANSWER, encoding="utf-8")
    ev.write_text("\n".join(EVIDENCE), encoding="utf-8")
    bib.write_text(BIB, encoding="utf-8")

    r1 = subprocess.run(
        [sys.executable, "-m", "app.cli", "support-bank",
         "--answer", str(ans), "--evidence", str(ev), "--out", str(bank_json)],
        cwd=backend, capture_output=True, text=True,
    )
    assert r1.returncode == 0, r1.stderr
    assert "支持库生成" in r1.stdout
    assert json.loads(bank_json.read_text(encoding="utf-8"))["bank"]["stats"]["claims"] == 3

    r2 = subprocess.run(
        [sys.executable, "-m", "app.cli", "support-bank", "--verify", str(bank_json)],
        cwd=backend, capture_output=True, text=True,
    )
    assert r2.returncode == 0, r2.stderr

    r3 = subprocess.run(
        [sys.executable, "-m", "app.cli", "manuscript-guard", str(ans),
         "--evidence", str(ev), "--bib", str(bib)],
        cwd=backend, capture_output=True, text=True,
    )
    assert r3.returncode == 0, r3.stderr
    assert "导出守卫" in r3.stdout

    r4 = subprocess.run(
        [sys.executable, "-m", "app.cli", "reference-inventory", str(bib)],
        cwd=backend, capture_output=True, text=True,
    )
    assert r4.returncode == 0, r4.stderr
    assert "去重 2 条" in r4.stdout
