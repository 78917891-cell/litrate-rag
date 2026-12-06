"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { DevLogRecord, Paper } from "@/lib/types";
import { formatTime, kindLabel } from "@/lib/format";
import { PROMPT_LOG_MARKDOWN } from "./prompt-log";

const KINDS = ["ingest", "embed", "rewrite", "vlm", "generate", "compare"];

export default function DevLogPage() {
  const [items, setItems] = useState<DevLogRecord[]>([]);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [stats, setStats] = useState<{ total: number; by_kind: Record<string, number> } | null>(null);
  const [kind, setKind] = useState<string>("");
  const [paperId, setPaperId] = useState<string>("");
  const [open, setOpen] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"runtime" | "history">("runtime");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, paperList, st] = await Promise.all([
        api.devlogs({ kind: kind || undefined, paper_id: paperId || undefined, limit: 200 }),
        api.listPapers(),
        api.devlogStats(),
      ]);
      setItems(list.items);
      setPapers(paperList);
      setStats(st);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [kind, paperId]);

  useEffect(() => {
    load();
  }, [load]);

  const download = () => {
    const blob = new Blob([PROMPT_LOG_MARKDOWN], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "PROMPT_LOG.md";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle
          title="开发日志 · Prompt 全链路留痕"
          hint="记录每一次模型调用的 Prompt、输出、模型与耗时，证明材料可复现"
          right={
            <div className="flex gap-2">
              <Button className="btn-ghost" onClick={load}>
                刷新
              </Button>
              <Button className="btn-primary" onClick={download}>
                下载 PROMPT_LOG.md
              </Button>
            </div>
          }
        />
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg bg-ink-100 p-0.5 text-xs">
            {(["runtime", "history"] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`rounded-md px-2.5 py-1 transition ${
                  tab === t ? "bg-white font-medium text-ink-900 shadow-sm" : "text-ink-600"
                }`}
              >
                {t === "runtime" ? "运行时日志" : "开发过程记录"}
              </button>
            ))}
          </div>
        </div>

        {tab === "runtime" ? (
          <>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <select className="input !w-auto" value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="">全部类型</option>
                {KINDS.map((k) => (
                  <option key={k} value={k}>
                    {kindLabel(k)}
                  </option>
                ))}
              </select>
              <select className="input !w-auto" value={paperId} onChange={(e) => setPaperId(e.target.value)}>
                <option value="">全部论文</option>
                {papers.map((p) => (
                  <option key={p.paper_id} value={p.paper_id}>
                    {p.title.slice(0, 40) || p.paper_id}
                  </option>
                ))}
              </select>
              {stats && (
                <span className="text-xs text-ink-500">
                  共 {stats.total} 条
                  {Object.entries(stats.by_kind).map(([k, v]) => ` · ${kindLabel(k)} ${v}`).join("")}
                </span>
              )}
            </div>

            {error && <ErrorBar message={error} onRetry={load} />}
            {loading ? (
              <Spinner label="加载日志…" />
            ) : items.length === 0 ? (
              <Empty title="暂无日志" hint="上传论文或提问后，模型调用会自动记录到这里" />
            ) : (
              <div className="max-h-[62vh] space-y-2 overflow-auto scroll-thin pr-1">
                {items.map((item) => {
                  const expanded = open === item.id;
                  return (
                    <div key={item.id} className="overflow-hidden rounded-xl border border-ink-200/70 bg-white shadow-card transition hover:border-brand-200">
                      <button
                        onClick={() => setOpen(expanded ? null : item.id)}
                        className="flex w-full items-center gap-3 px-3 py-2 text-left"
                      >
                        <span className="chip bg-brand-50 text-brand-700">{kindLabel(item.kind)}</span>
                        <span className="truncate text-xs text-ink-700">{item.model || item.provider}</span>
                        <span className="ml-auto shrink-0 text-[11px] text-ink-400">
                          {item.elapsed_ms}ms · {formatTime(item.ts)}
                        </span>
                        <span className="shrink-0 text-[11px] text-ink-400">{expanded ? "收起" : "展开"}</span>
                      </button>
                      {expanded && (
                        <div className="space-y-2 border-t border-ink-100 p-3">
                          <div>
                            <p className="mb-1 text-[11px] font-semibold text-ink-600">Prompt</p>
                            <pre className="max-h-64 overflow-auto scroll-thin rounded-lg bg-ink-900 p-3 font-mono text-[11px] leading-relaxed text-ink-100">
                              {item.prompt || "(空)"}
                            </pre>
                          </div>
                          <div>
                            <p className="mb-1 text-[11px] font-semibold text-ink-600">Output</p>
                            <pre className="max-h-64 overflow-auto scroll-thin rounded-lg bg-ink-50 p-3 font-mono text-[11px] leading-relaxed text-ink-800">
                              {item.output || "(空)"}
                            </pre>
                          </div>
                          {item.tags.length > 0 && (
                            <p className="text-[11px] text-ink-400">tags: {item.tags.join(", ")}</p>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        ) : (
          <pre className="max-h-[62vh] overflow-auto scroll-thin rounded-lg bg-ink-50 p-4 font-mono text-[11px] leading-relaxed text-ink-800">
            {PROMPT_LOG_MARKDOWN}
          </pre>
        )}
      </Card>
    </div>
  );
}
