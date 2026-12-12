"""护栏离线评分集：对拒答/免检索/结构化/逐句核查四类护栏做可复跑的确定性打分。

动机（借鉴 awesome-ai-apps 的 Guardrail Evaluation Harness）：护栏行为如果只靠
人工点几下来"感觉没问题"，就无法回归。本项目把可离线判定的护栏抽出来，用一份
声明式用例集逐条比对，输出通过率与退出码，便于评委复核、也便于改代码后防止回退。

覆盖三道护栏：
- retrieval：免检索判定（问候/致谢/元问题 vs 学术信号）；
- typed：结构化答案的字段抽取与确定性拒答；
- claims：逐句核查的"无证据不判幻觉"与数值保真降档。

这些判定全部是纯函数、零模型，因此本脚本无需 API Key、无需向量库、可在任意机器复跑。

用法：
    python backend/scripts/eval_guardrails.py
    python backend/scripts/eval_guardrails.py --json
    python backend/scripts/eval_guardrails.py --cases backend/tests/guardrail_cases.json

退出码：全部通过 0；存在失败 1；用例文件缺失或非法 2。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.pipelines.claim_check import check_claims  # noqa: E402
from app.pipelines.no_retrieve import decide_retrieval  # noqa: E402
from app.pipelines.typed_answer import build_typed_answer  # noqa: E402

DEFAULT_CASES = REPO_ROOT / "backend" / "tests" / "guardrail_cases.json"


def _dig(actual: dict, path: str):
    """按点路径取值：fields.value → actual["fields"]["value"]。"""
    cur = actual
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, (list, tuple)):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


def _run_retrieval(payload: dict) -> dict:
    decision = decide_retrieval(
        payload.get("question", ""),
        history_len=int(payload.get("history_len", 0) or 0),
    )
    return {"need_retrieve": decision.need_retrieve}


def _run_typed(payload: dict) -> dict:
    typed = build_typed_answer(
        payload.get("question", ""),
        payload.get("answer", ""),
        list(payload.get("blocks") or []),
    )
    return {
        "qtype": typed.qtype,
        "refused": typed.refused,
        "fields": dict(typed.fields),
        "missing": list(typed.missing),
        "confidence": typed.confidence,
    }


def _run_claims(payload: dict) -> dict:
    report = check_claims(payload.get("answer", ""), list(payload.get("blocks") or []))
    return {
        "total": report.total,
        "supported": report.supported,
        "partial": report.partial,
        "unsupported": report.unsupported,
        "unverifiable": report.unverifiable,
        "citation_mismatch": report.citation_mismatch,
        "ok": report.ok,
    }


RUNNERS = {"retrieval": _run_retrieval, "typed": _run_typed, "claims": _run_claims}


def evaluate(cases: list[dict]) -> dict:
    items: list[dict] = []
    for case in cases:
        guard = str(case.get("guard") or "")
        runner = RUNNERS.get(guard)
        if runner is None:
            items.append({
                "id": case.get("id", ""),
                "guard": guard,
                "passed": False,
                "error": f"未知护栏类型: {guard}",
            })
            continue
        actual = runner(case.get("input") or {})
        expect = case.get("expect") or {}
        mismatches = [
            {"path": path, "expected": want, "actual": _dig(actual, path)}
            for path, want in expect.items()
            if _dig(actual, path) != want
        ]
        items.append({
            "id": case.get("id", ""),
            "guard": guard,
            "note": case.get("note", ""),
            "passed": not mismatches,
            "mismatches": mismatches,
        })

    passed = sum(1 for i in items if i["passed"])
    return {
        "version": 1,
        "total": len(items),
        "passed": passed,
        "failed": len(items) - passed,
        "rate": round(passed / len(items), 4) if items else 0.0,
        "items": items,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(DEFAULT_CASES))
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = ap.parse_args()

    path = Path(args.cases)
    if not path.exists():
        print(f"FAIL 用例文件不存在: {path}")
        return 2
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        print(f"FAIL 用例文件无法解析: {exc}")
        return 2

    report = evaluate(list(payload.get("cases") or []))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for item in report["items"]:
            flag = "PASS" if item["passed"] else "FAIL"
            label = f"{item.get('id', '')} {item.get('guard', '')}"
            print(f"[{flag}] {label:<18} {item.get('note', '')}")
            for miss in item.get("mismatches", []):
                print(f"       └ {miss['path']}: 期望 {miss['expected']!r}，实际 {miss['actual']!r}")
        print("---")
        print(f"护栏通过 {report['passed']}/{report['total']}（{report['rate']:.1%}）")

    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
