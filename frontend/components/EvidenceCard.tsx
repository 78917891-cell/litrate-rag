"use client";

import type { Evidence } from "@/lib/types";
import { assetUrl } from "@/lib/api";
import { elementLabel, truncate } from "@/lib/format";
import Formula from "./Formula";

const TONE: Record<string, string> = {
  figure: "bg-violet-50 text-violet-700",
  table: "bg-sky-50 text-sky-700",
  formula: "bg-emerald-50 text-emerald-700",
  text: "bg-ink-100 text-ink-600",
};

export default function EvidenceCard({
  evidence,
  onJump,
}: {
  evidence: Evidence;
  onJump?: (evidence: Evidence) => void;
}) {
  const loc = [
    evidence.paper_title || evidence.paper_id,
    `第 ${evidence.page} 页`,
    evidence.figure_no ? `Figure ${evidence.figure_no}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="card overflow-hidden">
      <div className="flex items-center gap-2 border-b border-ink-100 px-3 py-2">
        <span className="rounded-md bg-brand-600 px-1.5 py-0.5 text-xs font-bold text-white">
          {evidence.evidence_id.replace("E", "")}
        </span>
        <span className={`chip ${TONE[evidence.element_type] ?? TONE.text}`}>
          {elementLabel(evidence.element_type)}
        </span>
        <span className="ml-auto text-xs text-ink-400">{evidence.score.toFixed(3)}</span>
      </div>

      <div className="space-y-2 p-3">
        <button
          onClick={() => onJump?.(evidence)}
          className="block w-full text-left text-xs font-medium text-ink-500 hover:text-brand-700"
        >
          {truncate(loc, 80)} ↗
        </button>

        {evidence.element_type === "figure" && evidence.image_url && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={assetUrl(evidence.image_url)}
            alt={evidence.text}
            className="max-h-48 w-full rounded-lg border border-ink-200 bg-white object-contain"
            loading="lazy"
          />
        )}

        {evidence.element_type === "table" && evidence.html && (
          <div className="max-h-48 overflow-auto scroll-thin rounded-lg border border-ink-200">
            <div className="rag-table" dangerouslySetInnerHTML={{ __html: evidence.html }} />
          </div>
        )}

        {evidence.element_type === "formula" ? (
          // 答案正文用 KaTeX，证据面板也得用——否则同一个公式在两处长得不一样，
          // 用户会以为"公式渲染"只做了一半。优先 latex 字段（后端已规整），回退原始文本。
          <div className="overflow-x-auto scroll-thin rounded-lg bg-ink-50 px-3 py-2">
            <Formula latex={evidence.latex || evidence.text} display />
            {evidence.latex && evidence.latex !== evidence.text && (
              <code className="mt-1 block text-xs leading-relaxed text-ink-400">
                原文：{evidence.text}
              </code>
            )}
          </div>
        ) : null}

        <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink-700">
          {truncate(evidence.text, 420)}
        </p>

        {evidence.vlm_note && (
          <div className="rounded-lg bg-violet-50 px-2.5 py-2">
            <p className="mb-1 text-xs font-semibold text-violet-700">VLM 视觉解读</p>
            <p className="whitespace-pre-wrap text-xs leading-relaxed text-violet-900/80">
              {truncate(evidence.vlm_note, 600)}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
