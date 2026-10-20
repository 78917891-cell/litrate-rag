"""④ 生成模块入口：Qwen-VL 图文生成 + 引用校验 + SSE 流式输出。

真正实现：`app/services/generation.py`（流程）、`app/adapters/llm.py`（LLM / VLM 调用）、
`app/pipelines/prompts.py`（全部 Prompt，带 PROMPT_VERSION）。

用法（在 backend/ 目录执行）：
    python generation.py "这篇论文的核心创新点是什么？"
    python generation.py "Figure 3 在论证什么？" --stream        # 模拟 SSE 分块输出
    python generation.py "对比两篇论文" --preset ablation        # 用研读预设模板
    python generation.py "损失函数怎么设计？" --json out.json

输出包含：
    - 答案正文（结论 / 细节展开 / 推断（非原文）/ 证据不足说明 四段隔离）
    - 每条证据的来源：论文 + 页码 + 图/表编号
    - 检索轨迹：意图识别 → topK → 证据 token 预算 → 各阶段耗时
    - degraded 标记：未配 LLM_API_KEY 时答案是证据摘录，会被醒目标注，不冒充模型生成
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from runtime import BACKEND_DIR, bootstrap, rebuild_bm25, warn_if_degraded

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


async def answer(question: str, paper_ids: list[str], preset: str = ""):
    settings, container = bootstrap()
    warn_if_degraded(settings, container)
    rebuild_bm25(container)

    from app.schemas.chat import ChatRequest
    from app.services.generation import GenerationService

    req = ChatRequest(question=question, paper_ids=paper_ids, preset=preset)
    return await GenerationService(container).answer(req)


async def stream_answer(question: str, paper_ids: list[str], preset: str = "") -> None:
    settings, container = bootstrap()
    warn_if_degraded(settings, container)
    rebuild_bm25(container)

    from app.schemas.chat import ChatRequest
    from app.services.generation import GenerationService

    req = ChatRequest(question=question, paper_ids=paper_ids, preset=preset)
    n_evidences = 0
    async for event in GenerationService(container).stream_answer(req):
        kind = event.get("type")
        if kind == "meta":
            n_evidences = len(event.get("evidences", []))
            if event.get("degraded"):
                print(f"⚠ 降级模式：{event.get('degraded_reason', '')}\n")
            for s in event.get("stages", [])[:6]:
                print(f"  · {s.get('name'):<16}{s.get('detail', '')[:50]}")
            print()
        elif kind == "delta":
            print(event.get("text", ""), end="", flush=True)
        elif kind == "done":
            print(f"\n\n✓ 完成：{len(event.get('citations', []))} 条引用 ｜ "
                  f"{event.get('elapsed_ms')} ms ｜ 证据 {n_evidences} 条")
    print()


def print_result(resp) -> None:
    if getattr(resp, "degraded", False):
        print("⚠ 降级模式：未配置 LLM_API_KEY，以下为证据原文摘录（非大模型生成）\n")
    print(resp.answer)
    print()

    if getattr(resp, "evidences", None):
        print(f"引用证据 {len(resp.evidences)} 条：")
        for ev in resp.evidences:
            loc = f"p{ev.page}"
            if ev.figure_no:
                loc += f" · Fig.{ev.figure_no}"
            if ev.latex:
                loc += " · LaTeX"
            if ev.html:
                loc += " · Table"
            flag = "  [低于置信门控]" if getattr(ev, "below_gate", False) else ""
            print(f"  {ev.citation_ref} {ev.paper_title[:38]:<38}{loc:<18}{ev.element_type}{flag}")
            print(f"        {ev.text[:100]}")
            if ev.image_url:
                print(f"        配图：{ev.image_url}")
            if ev.vlm_note:
                print(f"        VLM：{ev.vlm_note[:80]}")
    trace = getattr(resp, "trace", None)
    if trace:
        print()
        print("检索轨迹：")
        if trace.rewritten_query and trace.rewritten_query != trace.original_query:
            print(f"  查询改写   {trace.original_query[:28]} → {trace.rewritten_query[:28]}")
        if trace.expanded_query and trace.expanded_query != trace.rewritten_query:
            print(f"  双语扩展   {trace.expanded_query[:56]}")
        print(f"  意图路由   {trace.intent} → topK={trace.top_k} / 证据预算 {trace.evidence_budget} tokens")
        print(f"  置信门控   阈值 {round(trace.gate_threshold, 4)} ｜ 丢弃噪声 {trace.noise_filtered} 条")
        print(f"  候选阶梯   {len(trace.candidates)} 条，其中置信线以下 "
              f"{sum(1 for c in trace.candidates if c.below_gate)} 条")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="检索增强生成（Qwen-VL + 引用校验）")
    ap.add_argument("question", help="要问的问题")
    ap.add_argument("--paper-ids", nargs="*", default=[], help="限定论文范围")
    ap.add_argument("--preset", default="", help="研读预设模板 id（见 /chat/presets）")
    ap.add_argument("--stream", action="store_true", help="流式输出（模拟 SSE 分块）")
    ap.add_argument("--json", dest="json_out", default="", help="导出 JSON 到该路径")
    args = ap.parse_args(argv)

    if args.stream:
        asyncio.run(stream_answer(args.question, args.paper_ids, args.preset))
        return 0

    resp = asyncio.run(answer(args.question, args.paper_ids, args.preset))

    if args.json_out:
        payload = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
        Path(args.json_out).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        print(f"✓ 已导出 → {args.json_out}")
        return 0

    print_result(resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
