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
    <div className="card animate-fadeUp p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <Link
            href={`/papers/${paper.paper_id}`}
            className="line-clamp-2 text-sm font-semibold text-ink-900 hover:text-brand-700"
          >
            {truncate(paper.title, 130) || `论文 ${paper.paper_id}`}
          </Link>
          <p className="mt-1 truncate text-xs text-ink-500">
            {[paper.authors, paper.venue, paper.year].filter(Boolean).join(" · ") || "元数据未识别"}
          </p>
        </div>
        <Badge tone={TONE[paper.status] ?? "neutral"}>{statusLabel(paper.status)}</Badge>
      </div>

      {paper.status === "failed" && paper.message && (
        <p className="mt-2 rounded-md bg-rose-50 px-2 py-1 text-xs text-rose-700">
          {truncate(paper.message, 160)}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-600">
        <span>{paper.page_count} 页</span>
        <span>正文 {paper.n_text}</span>
        <span>图 {paper.n_figure}</span>
        <span>表 {paper.n_table}</span>
        <span>公式 {paper.n_formula}</span>
        <span>分块 {paper.n_chunk}</span>
        {paper.parse_engine && <span className="chip bg-ink-100 text-ink-600">{paper.parse_engine}</span>}
      </div>

      <div className="mt-3 flex items-center gap-2 border-t border-ink-100 pt-3">
        <Link href={`/papers/${paper.paper_id}`} className="btn-ghost !px-2.5 !py-1.5 text-xs">
          预览
        </Link>
        <Link href={`/chat?paper=${paper.paper_id}`} className="btn-ghost !px-2.5 !py-1.5 text-xs">
          精读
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
          className="text-xs font-medium text-rose-600 hover:underline"
          onClick={() => onDelete(paper.paper_id)}
        >
          删除
        </button>
      </div>
    </div>
  );
}
