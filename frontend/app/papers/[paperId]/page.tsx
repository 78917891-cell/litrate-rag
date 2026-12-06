"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import ElementGallery from "@/components/ElementGallery";
import OutlineTree from "@/components/OutlineTree";
import { Badge, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { API_BASE, api, assetUrl } from "@/lib/api";
import type { Element, PaperDetail } from "@/lib/types";
import { truncate } from "@/lib/format";

type Tab = "figure" | "table" | "formula";

export default function PaperDetailPage() {
  const params = useParams<{ paperId: string }>();
  const paperId = params?.paperId ?? "";

  const [paper, setPaper] = useState<PaperDetail | null>(null);
  const [elements, setElements] = useState<Element[]>([]);
  const [tab, setTab] = useState<Tab>("figure");
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<"pdf" | "image">("pdf");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!paperId) return;
    try {
      const [detail, els] = await Promise.all([
        api.getPaper(paperId),
        api.getElements(paperId),
      ]);
      setPaper(detail);
      setElements(els);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [paperId]);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return (
      <div className="grid place-items-center py-24">
        <Spinner label="加载论文…" />
      </div>
    );
  }

  if (error || !paper) {
    return (
      <Card>
        <ErrorBar message={error || "论文不存在"} onRetry={load} />
        <Link href="/" className="btn-ghost">
          返回论文库
        </Link>
      </Card>
    );
  }

  const filtered = elements.filter((e) => e.element_type === tab);

  return (
    <div className="space-y-4">
      <div className="card flex flex-wrap items-center gap-3 p-4">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand-50 to-brand-100 text-brand-600 ring-1 ring-inset ring-brand-100">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
            <path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z" />
            <path d="M14 3v5h5M9 13h6M9 17h4" />
          </svg>
        </span>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-[17px] font-semibold tracking-tight text-ink-900">
            {truncate(paper.title, 120) || paper.paper_id}
          </h1>
          <p className="mt-0.5 truncate text-xs text-ink-500">
            {[paper.authors, paper.venue, paper.year].filter(Boolean).join(" · ") || "元数据未识别"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={paper.status === "ready" ? "green" : "amber"}>{paper.status}</Badge>
          <Link href={`/chat?paper=${paper.paper_id}`} className="btn-primary">
            精读这篇
          </Link>
          <Link href="/compare" className="btn-ghost">
            加入对比
          </Link>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <Card padded={false} className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-ink-200 px-3 py-2">
            <div className="flex rounded-lg bg-ink-100 p-0.5 text-xs">
              {(["pdf", "image"] as const).map((m) => (
                <button
                  key={m}
                  onClick={() => setMode(m)}
                  className={`rounded-md px-2.5 py-1 transition ${
                    mode === m ? "bg-white font-medium text-ink-900 shadow-sm" : "text-ink-600"
                  }`}
                >
                  {m === "pdf" ? "PDF 视图" : "页面图片"}
                </button>
              ))}
            </div>
            <span className="text-xs text-ink-500">
              第 {page} / {paper.page_count} 页
            </span>
            <div className="ml-auto flex items-center gap-1">
              <button
                className="btn-ghost !px-2 !py-1 text-xs"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                上一页
              </button>
              <button
                className="btn-ghost !px-2 !py-1 text-xs"
                onClick={() => setPage((p) => Math.min(paper.page_count || 1, p + 1))}
              >
                下一页
              </button>
            </div>
          </div>

          <div className="h-[calc(100vh-260px)] min-h-[420px] bg-ink-100">
            {mode === "pdf" ? (
              <iframe
                key={`${paper.paper_id}-pdf`}
                src={`${API_BASE}/papers/${paper.paper_id}/file#page=${page}`}
                className="h-full w-full"
                title="PDF 预览"
              />
            ) : (
              <div className="h-full overflow-auto scroll-thin p-3">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={`${API_BASE}/papers/${paper.paper_id}/pages/${page}`}
                  alt={`第 ${page} 页`}
                  className="mx-auto rounded-lg bg-white shadow-card"
                />
              </div>
            )}
          </div>
        </Card>

        <div className="space-y-4">
          <Card>
            <SectionTitle title="章节大纲" hint="点击跳转到对应页" />
            <div className="max-h-[320px] overflow-auto scroll-thin">
              <OutlineTree nodes={paper.outline} onJump={(p) => setPage(p)} />
            </div>
          </Card>

          {paper.abstract && (
            <Card>
              <SectionTitle title="摘要" />
              <p className="text-xs leading-relaxed text-ink-700">{truncate(paper.abstract, 600)}</p>
            </Card>
          )}

          <Card>
            <SectionTitle
              title="版面元素"
              right={
                <div className="flex rounded-lg bg-ink-100 p-0.5 text-xs">
                  {(["figure", "table", "formula"] as Tab[]).map((t) => (
                    <button
                      key={t}
                      onClick={() => setTab(t)}
                      className={`rounded-md px-2 py-1 transition ${
                        tab === t ? "bg-white font-medium text-ink-900 shadow-sm" : "text-ink-600"
                      }`}
                    >
                      {t === "figure" ? "插图" : t === "table" ? "表格" : "公式"}
                    </button>
                  ))}
                </div>
              }
            />
            <div className="max-h-[420px] overflow-auto scroll-thin">
              {filtered.length === 0 ? (
                <Empty title={`没有提取到${tab === "figure" ? "插图" : tab === "table" ? "表格" : "公式"}`} />
              ) : (
                <ElementGallery elements={filtered} onJump={(p) => setPage(p)} />
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
