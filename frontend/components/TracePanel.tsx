"use client";

import { useState } from "react";
import type { RetrievalTrace } from "@/lib/types";
import { truncate } from "@/lib/format";

const INTENT_LABEL: Record<string, string> = {
  simple: "简单问答",
  complex: "复杂问答",
  cross_paper: "跨论文对比",
};

const INTENT_TONE: Record<string, string> = {
  simple: "bg-slate-100 text-slate-600",
  complex: "bg-brand-50 text-brand-700",
  cross_paper: "bg-amber-50 text-amber-700",
};

function Step({ n, label, children }: { n: string; label: string; children: React.ReactNode }) {
  return (
    <div className="relative pl-6">
      <span className="absolute left-0 top-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-brand-100 text-[10px] font-bold text-brand-700">
        {n}
      </span>
      <p className="text-[11px] font-semibold text-ink-500">{label}</p>
      <div className="mt-0.5 text-xs leading-relaxed text-ink-800">{children}</div>
    </div>
  );
}

/**
 * 检索轨迹面板：把"系统到底做了什么"摊开给用户看。
 * 查询流水线（原始 → 改写 → 双语扩展 → 子查询）+ 完整候选阶梯
 * （每路召回排名 / 融合分 / 精排分 / 是否入选）。
 */
export default function TracePanel({ trace }: { trace: RetrievalTrace }) {
  const [open, setOpen] = useState(false);
  const total = trace.candidates.length;
  const selectedCount = trace.candidates.filter((c) => c.selected).length;
  const noiseFiltered = trace.noise_filtered ?? 0;
  const gateThreshold = trace.gate_threshold ?? 0;

  return (
    <div className="card overflow-hidden">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-ink-50"
      >
        <span className="text-xs font-semibold text-ink-800">检索轨迹</span>
        <span className={`chip ${INTENT_TONE[trace.intent] ?? INTENT_TONE.simple}`}>
          {INTENT_LABEL[trace.intent] ?? trace.intent}
        </span>
        <span className="text-[11px] text-ink-400">
          topK {trace.top_k} · {total} 候选 → {selectedCount} 入选
        </span>
        {noiseFiltered > 0 && (
          <span
            className="chip bg-rose-50 text-rose-700"
            title={`精排分低于 ${gateThreshold.toFixed(3)} 的候选被判为噪声并丢弃`}
          >
            噪声过滤 {noiseFiltered}
          </span>
        )}
        <span className="ml-auto shrink-0 text-[11px] text-ink-400">{open ? "收起 ▲" : "展开 ▼"}</span>
      </button>

      {open && (
        <div className="space-y-3 border-t border-ink-100 p-3">
          {/* 查询流水线 */}
          <div className="space-y-2.5">
            <Step n="1" label="原始问题">{trace.original_query || "—"}</Step>
            {trace.rewritten_query ? (
              <Step n="2" label="查询改写">{trace.rewritten_query}</Step>
            ) : null}
            {trace.expand_terms.length > 0 ? (
              <Step n="3" label={`双语扩展（+${trace.expand_terms.length}）`}>
                <div className="flex flex-wrap gap-1">
                  {trace.expand_terms.map((t) => (
                    <span key={t} className="chip bg-violet-50 text-violet-700">
                      +{t}
                    </span>
                  ))}
                </div>
              </Step>
            ) : null}
            {trace.sub_queries.length > 0 ? (
              <Step n="4" label={`子查询分解（${trace.sub_queries.length}）`}>
                <ol className="list-inside list-decimal space-y-0.5">
                  {trace.sub_queries.map((q, i) => (
                    <li key={i} className="text-[11px] text-ink-700">
                      {q}
                    </li>
                  ))}
                </ol>
              </Step>
            ) : null}
            {trace.evidence_budget > 0 ? (
              <Step n="5" label="证据 token 预算">
                <div className="flex items-center gap-2">
                  <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-200">
                    <span
                      className="block h-1.5 rounded-full bg-brand-400"
                      style={{
                        width: `${Math.min(100, (trace.evidence_tokens / trace.evidence_budget) * 100)}%`,
                      }}
                    />
                  </span>
                  <span className="shrink-0 text-[11px] text-ink-500">
                    {trace.evidence_tokens} / {trace.evidence_budget} tok
                  </span>
                </div>
              </Step>
            ) : null}
          </div>

          {/* 候选阶梯 */}
          <div>
            <p className="mb-1.5 text-[11px] font-semibold text-ink-500">
              候选阶梯（召回排名 → RRF 融合 → 精排 → 入选）
            </p>
            <div className="max-h-64 overflow-auto scroll-thin rounded-lg border border-ink-200">
              <table className="w-full text-[11px]">
                <thead className="sticky top-0 bg-ink-50 text-ink-500">
                  <tr>
                    <th className="px-1.5 py-1 text-left font-medium">#</th>
                    <th className="px-1.5 py-1 text-left font-medium">位置</th>
                    <th className="px-1.5 py-1 text-right font-medium">dense</th>
                    <th className="px-1.5 py-1 text-right font-medium">sparse</th>
                    <th className="px-1.5 py-1 text-right font-medium">融合</th>
                    <th className="px-1.5 py-1 text-right font-medium">精排</th>
                    <th className="px-1.5 py-1 text-center font-medium">入选</th>
                  </tr>
                </thead>
                <tbody>
                  {trace.candidates.map((c, i) => {
                    const gated = Boolean(c.below_gate);
                    return (
                      <tr
                        key={c.chunk_id}
                        className={[
                          c.selected ? "bg-brand-50/60" : "border-t border-ink-50",
                          gated ? "opacity-45" : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                        title={gated ? "精排分低于置信门控阈值，已作为噪声丢弃" : undefined}
                      >
                        <td className="px-1.5 py-1 text-ink-400">{i + 1}</td>
                        <td className="px-1.5 py-1">
                          <span className="font-medium text-ink-700">
                            {truncate(c.paper_title || c.paper_id, 16)}
                          </span>
                          <span className="ml-1 text-ink-400">p{c.page}</span>
                          {c.figure_no ? (
                            <span className="ml-1 text-violet-600">Fig{c.figure_no}</span>
                          ) : null}
                        </td>
                        <td className="px-1.5 py-1 text-right text-ink-600">{c.dense_rank ?? "—"}</td>
                        <td className="px-1.5 py-1 text-right text-ink-600">{c.sparse_rank ?? "—"}</td>
                        <td className="px-1.5 py-1 text-right text-ink-600">
                          {c.fused_score.toFixed(4)}
                        </td>
                        <td className="px-1.5 py-1 text-right font-medium text-ink-800">
                          {c.rerank_score.toFixed(3)}
                          {gated ? (
                            <span className="ml-1 text-[10px] font-normal text-rose-500">
                              ✕ 门控
                            </span>
                          ) : null}
                        </td>
                        <td className="px-1.5 py-1 text-center">
                          {c.selected ? (
                            <span className="font-bold text-brand-600">✓</span>
                        ) : (
                          <span className="text-ink-300">—</span>
                        )}
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-1 text-[10px] text-ink-400">
              ✓ = 最终进入证据组装的块；— = 召回但被精排淘汰；✕ 门控 = 精排分低于置信门控阈值
              {gateThreshold > 0 ? `（${gateThreshold.toFixed(3)}）` : ""}
              ，被判为噪声直接丢弃，不会送进生成。排名越靠前说明该路召回越靠前。
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
