"use client";

import type { ConflictNote } from "@/lib/types";

/**
 * 证据冲突提示卡：多篇论文在同一指标/同一基准上结论不一致时，
 * 在回答上方显式警示，并列出来源论文（可跳转 PDF 对应页）。
 * 设计原则：宁可提示，不静默融合。
 */
export default function ConflictCard({
  conflicts,
  onJump,
}: {
  conflicts: ConflictNote[];
  onJump?: (paperId: string, page: number) => void;
}) {
  if (conflicts.length === 0) return null;

  return (
    <div className="mb-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5">
      <p className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-amber-800">
        <span>⚠️</span> 检测到 {conflicts.length} 处证据冲突
      </p>
      <div className="space-y-2">
        {conflicts.map((c) => (
          <div key={c.conflict_id} className="rounded-md bg-white/70 px-2.5 py-2">
            <p className="text-[11px] font-medium text-amber-900">
              <span className="mr-1.5 rounded bg-amber-200/70 px-1 py-0.5 text-[10px] font-bold text-amber-800">
                {c.kind === "metric" ? "指标冲突" : "立场冲突"}
              </span>
              {c.topic}
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-amber-900/80">{c.detail}</p>
            <div className="mt-1.5 flex flex-wrap gap-1">
              {c.papers.map((p) => (
                <button
                  key={`${p.paper_id}-${p.page}-${p.evidence_id}`}
                  onClick={() => onJump?.(p.paper_id, p.page)}
                  className="rounded border border-amber-300 bg-white px-1.5 py-0.5 text-[10px] text-amber-800 transition-colors hover:bg-amber-100"
                >
                  {p.paper_title || p.paper_id} · p{p.page} ↗
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-1.5 text-[10px] text-amber-700/70">
        以上论文结论不一致，回答已并列呈现，未做静默融合
      </p>
    </div>
  );
}
