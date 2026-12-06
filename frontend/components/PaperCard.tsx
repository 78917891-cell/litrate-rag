"use client";

import Link from "next/link";
import type { Paper } from "@/lib/types";
import { formatTime, statusLabel, truncate } from "@/lib/format";
import { Badge } from "./ui";

const TONE: Record<string, "green" | "amber" | "rose" | "brand" | "neutral"> = {
  ready: "green",
  pending: "neutral",
  parsing: "brand",
  embedding: "brand",
  failed: "rose",
};

export default function PaperCard({
  paper,
  onDelete,
  onReingest,
  onBibtex,
}: {
  paper: Paper;
  onDelete: (id: string) => void;
  onReingest: (id: string) => void;
  onBibtex: (id: string) => void;
}) {
  const busy = paper.status === "parsing" || paper.status === "embedding" || paper.status === "pending";

  return (
    <div className="card card-hover animate-fadeUp overflow-hidden p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 gap-2.5">
          <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand-50 to-brand-100 text-brand-600 ring-1 ring-inset ring-brand-100">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
              <path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z" />
              <path d="M14 3v5h5M9 13h6M9 17h4" />
            </svg>
          </span>
          <div className="min-w-0">
            <Link
              href={`/papers/${paper.paper_id}`}
              className="line-clamp-2 text-sm font-semibold leading-snug text-ink-900 transition hover:text-brand-700"
            >
              {truncate(paper.title, 130) || `论文 ${paper.paper_id}`}
            </Link>
            <p className="mt-1 truncate text-xs text-ink-500">
              {[paper.authors, paper.venue, paper.year].filter(Boolean).join(" · ") || "元数据未识别"}
            </p>
          </div>
        </div>
        <Badge tone={TONE[paper.status] ?? "neutral"}>{statusLabel(paper.status)}</Badge>
      </div>

      {paper.status === "failed" && paper.message && (
        <p className="mt-3 rounded-lg bg-rose-50 px-2.5 py-1.5 text-xs leading-relaxed text-rose-700">
          {truncate(paper.message, 160)}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px] text-ink-600">
        {[
          ["页数", paper.page_count],
          ["正文", paper.n_text],
          ["图", paper.n_figure],
          ["表", paper.n_table],
          ["公式", paper.n_formula],
          ["分块", paper.n_chunk],
        ].map(([label, value]) => (
          <span key={label as string} className="rounded-md bg-ink-50 px-2 py-0.5 text-ink-600">
            {label} <span className="font-semibold text-ink-800">{value}</span>
          </span>
        ))}
        {paper.parse_engine && <span className="chip bg-brand-50 text-brand-700">{paper.parse_engine}</span>}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-ink-100 pt-3">
        <Link href={`/chat?paper=${paper.paper_id}`} className="btn-primary !px-3 !py-1.5 text-xs">
          精读
        </Link>
        <Link href={`/papers/${paper.paper_id}`} className="btn-ghost !px-2.5 !py-1.5 text-xs">
          预览
        </Link>
        <button
          className="btn-ghost !px-2.5 !py-1.5 text-xs"
          disabled={busy}
          onClick={() => onReingest(paper.paper_id)}
        >
          重新入库
        </button>
        <button
          className="btn-ghost !px-2.5 !py-1.5 text-xs font-medium text-brand-700"
          disabled={busy}
          onClick={() => onBibtex(paper.paper_id)}
          title="导出该论文的 BibTeX 引用条目"
        >
          BibTeX
        </button>
        <span className="ml-auto text-[11px] text-ink-400">{formatTime(paper.created_at)}</span>
        <button
          className="rounded-md px-1.5 py-1 text-xs font-medium text-rose-500 transition hover:bg-rose-50 hover:text-rose-700"
          onClick={() => onDelete(paper.paper_id)}
        >
          删除
        </button>
      </div>
    </div>
  );
}
