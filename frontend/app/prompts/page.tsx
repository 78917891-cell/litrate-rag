"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { PromptVersion } from "@/lib/types";

export default function PromptVersionsPage() {
  const [items, setItems] = useState<PromptVersion[]>([]);
  const [current, setCurrent] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.promptVersions();
      setItems(data.items);
      setCurrent(data.current);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // 默认展开当前生效版本
  useEffect(() => {
    if (current && open === null) setOpen(current);
  }, [current, open]);

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle
          title="Prompt 版本管理"
          hint="每一次提示词改动都对应一次真实的 bad case 复盘，版本号与代码常量自动对齐"
          right={
            <Button className="btn-ghost" onClick={load}>
              刷新
            </Button>
          }
        />

        {current && (
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <span className="text-xs text-ink-500">当前生效版本</span>
            <span className="chip bg-emerald-50 text-emerald-700">{current}</span>
            <span className="text-xs text-ink-400">
              共 {items.length} 个版本 · 该版本号直接读取自 pipelines/prompts.py
            </span>
          </div>
        )}

        {error && <ErrorBar message={error} onRetry={load} />}

        {loading ? (
          <Spinner label="加载版本档案…" />
        ) : items.length === 0 ? (
          <Empty title="暂无版本记录" hint="在 prompts.py 中定义版本后即可在此查看" />
        ) : (
          <div className="space-y-3">
            {items.map((v) => {
              const expanded = open === v.version;
              const isCurrent = v.status === "current";
              return (
                <div
                  key={v.version}
                  className={`rounded-2xl border shadow-card transition hover:shadow-pop ${
                    isCurrent ? "border-emerald-200 bg-emerald-50/40" : "border-ink-200/70 bg-white"
                  }`}
                >
                  <button
                    onClick={() => setOpen(expanded ? null : v.version)}
                    className="flex w-full items-center gap-3 px-4 py-3 text-left"
                  >
                    <span
                      className={`chip ${
                        isCurrent ? "bg-emerald-600 text-white" : "bg-ink-100 text-ink-600"
                      }`}
                    >
                      {v.version}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-sm text-ink-800">{v.summary}</span>
                    <span className="shrink-0 text-[11px] text-ink-400">
                      {expanded ? "收起" : "展开详情"}
                    </span>
                  </button>

                  {expanded && (
                    <div className="space-y-3 border-t border-ink-100 p-4">
                      {v.problem && (
                        <div>
                          <p className="mb-1 text-[11px] font-semibold text-ink-600">
                            上一版暴露的问题（bad case 驱动）
                          </p>
                          <p className="rounded-lg bg-amber-50 p-3 text-xs leading-relaxed text-amber-900">
                            {v.problem}
                          </p>
                        </div>
                      )}

                      {v.changes.length > 0 && (
                        <div>
                          <p className="mb-1 text-[11px] font-semibold text-ink-600">本版改动</p>
                          <ul className="space-y-1">
                            {v.changes.map((c, i) => (
                              <li key={i} className="flex gap-2 text-xs leading-relaxed text-ink-700">
                                <span className="shrink-0 text-brand-600">•</span>
                                <span>{c}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {v.snippet && (
                        <div>
                          <p className="mb-1 text-[11px] font-semibold text-ink-600">代表性片段</p>
                          <pre className="max-h-56 overflow-auto scroll-thin rounded-lg bg-ink-900 p-3 font-mono text-[11px] leading-relaxed text-ink-100">
                            {v.snippet}
                          </pre>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <Card>
        <SectionTitle
          title="演进闭环"
          hint="评测发现 bad case → 归类错误类型 → 调整 Prompt → 复跑评测 → 版本留痕"
        />
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-600">
          {["入库解析", "检索问答", "评测迭代", "Bad Case 归类", "Prompt 升级", "版本归档"].map(
            (step, i, arr) => (
              <span key={step} className="flex items-center gap-2">
                <span className="chip bg-brand-50 text-brand-700">{step}</span>
                {i < arr.length - 1 && <span className="text-ink-300">→</span>}
              </span>
            )
          )}
        </div>
      </Card>
    </div>
  );
}
