"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import {
  ERROR_TYPE_LABELS,
  type ErrorType,
  type FeedbackRecord,
  type FeedbackStats,
} from "@/lib/types";
import { formatTime } from "@/lib/format";

const TYPE_COLORS: Record<ErrorType, string> = {
  hallucination: "bg-rose-50 text-rose-700",
  citation: "bg-amber-50 text-amber-700",
  figure: "bg-violet-50 text-violet-700",
  metric: "bg-sky-50 text-sky-700",
  other: "bg-ink-100 text-ink-600",
};

function errorTypeLabel(t: string): string {
  return ERROR_TYPE_LABELS[t as ErrorType] ?? t;
}

function errorTypeColor(t: string): string {
  return TYPE_COLORS[t as ErrorType] ?? TYPE_COLORS.other;
}

export default function BadCasePage() {
  const [items, setItems] = useState<FeedbackRecord[]>([]);
  const [stats, setStats] = useState<FeedbackStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [filter, setFilter] = useState<string>("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, st] = await Promise.all([api.feedbackBadCases(200), api.feedbackStats()]);
      setItems(list);
      setStats(st);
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

  const filtered = filter ? items.filter((i) => i.error_type === filter) : items;
  const byType = stats?.by_error_type ?? {};
  const typedTotal = Object.values(byType).reduce((a, b) => a + b, 0);

  const metrics = stats
    ? [
        { label: "总反馈", value: String(stats.total), tone: "text-ink-900" },
        { label: "点赞", value: String(stats.up), tone: "text-emerald-600" },
        { label: "点踩", value: String(stats.down), tone: "text-rose-600" },
        {
          label: "好评率",
          value: `${(stats.up_rate * 100).toFixed(0)}%`,
          tone: stats.up_rate >= 0.8 ? "text-emerald-600" : "text-amber-600",
        },
      ]
    : [];

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle
          title="Bad Case 复盘"
          hint="点踩样本按错误类型归类，定向反哺 Prompt 调参与评测集扩充（科研严谨性）"
          right={
            <Button className="btn-ghost" onClick={load}>
              刷新
            </Button>
          }
        />

        {stats && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {metrics.map((m) => (
                <div key={m.label} className="stat-card card-hover">
                  <p className="flex items-center justify-between gap-2 text-[11px] font-medium text-ink-500">
                    {m.label}
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-brand-400" />
                  </p>
                  <p className={`mt-2 text-[24px] font-semibold leading-tight tracking-tight ${m.tone}`}>{m.value}</p>
                </div>
              ))}
            </div>

            {typedTotal > 0 && (
              <div>
                <p className="mb-1.5 text-[11px] font-semibold text-ink-600">错误类型分布</p>
                <div className="space-y-1.5">
                  {Object.entries(byType)
                    .sort((a, b) => b[1] - a[1])
                    .map(([type, count]) => (
                      <button
                        key={type}
                        onClick={() => setFilter(filter === type ? "" : type)}
                        className={`flex w-full items-center gap-2 rounded-xl border px-2.5 py-1.5 text-left shadow-sm transition ${
                          filter === type
                            ? "border-brand-300 bg-brand-50"
                            : "border-ink-200 bg-white hover:bg-ink-50"
                        }`}
                      >
                        <span className={`chip ${errorTypeColor(type)}`}>{errorTypeLabel(type)}</span>
                        <span className="min-w-0 flex-1">
                          <span
                            className="block h-1.5 rounded-full bg-brand-500"
                            style={{ width: `${(count / typedTotal) * 100}%` }}
                          />
                        </span>
                        <span className="shrink-0 text-[11px] text-ink-500">{count} 例</span>
                      </button>
                    ))}
                </div>
              </div>
            )}
          </div>
        )}

        {error && <ErrorBar message={error} onRetry={load} />}
      </Card>

      <Card>
        <SectionTitle
          title={filter ? `Bad Case 列表 · ${errorTypeLabel(filter)}` : "Bad Case 列表"}
          hint="点击展开查看原始问题、系统回答与用户备注"
        />

        {loading ? (
          <Spinner label="加载 bad case…" />
        ) : filtered.length === 0 ? (
          <Empty
            title="暂无 bad case"
            hint="在对话中对回答点踩并选择错误类型后，样本会出现在这里"
          />
        ) : (
          <div className="max-h-[60vh] space-y-2 overflow-auto scroll-thin pr-1">
            {filtered.map((item) => {
              const expanded = open === item.feedback_id;
              return (
                <div
                  key={item.feedback_id}
                  className="overflow-hidden rounded-2xl border border-ink-200/70 bg-white shadow-card"
                >
                  <button
                    onClick={() => setOpen(expanded ? null : item.feedback_id)}
                    className="flex w-full items-center gap-2 px-3 py-2 text-left"
                  >
                    {item.error_type ? (
                      <span className={`chip ${errorTypeColor(item.error_type)}`}>
                        {errorTypeLabel(item.error_type)}
                      </span>
                    ) : (
                      <span className="chip bg-ink-100 text-ink-500">未归类</span>
                    )}
                    <span className="min-w-0 flex-1 truncate text-xs text-ink-700">
                      {item.question}
                    </span>
                    <span className="shrink-0 text-[11px] text-ink-400">
                      {formatTime(item.created_at)}
                    </span>
                    <span className="shrink-0 text-[11px] text-ink-400">
                      {expanded ? "收起" : "展开"}
                    </span>
                  </button>

                  {expanded && (
                    <div className="space-y-2 border-t border-ink-100 p-3">
                      <div>
                        <p className="mb-1 text-[11px] font-semibold text-ink-600">问题</p>
                        <p className="whitespace-pre-wrap rounded-lg bg-ink-50 p-2 text-[11px] leading-relaxed text-ink-800">
                          {item.question}
                        </p>
                      </div>
                      <div>
                        <p className="mb-1 text-[11px] font-semibold text-ink-600">系统回答</p>
                        <p className="max-h-48 overflow-auto scroll-thin whitespace-pre-wrap rounded-lg bg-ink-50 p-2 text-[11px] leading-relaxed text-ink-800">
                          {item.answer}
                        </p>
                      </div>
                      {item.comment && (
                        <div>
                          <p className="mb-1 text-[11px] font-semibold text-ink-600">用户备注</p>
                          <p className="whitespace-pre-wrap rounded-lg bg-amber-50 p-2 text-[11px] leading-relaxed text-amber-900">
                            {item.comment}
                          </p>
                        </div>
                      )}
                      {item.paper_ids.length > 0 && (
                        <p className="text-[11px] text-ink-400">
                          涉及论文：{item.paper_ids.join(", ")}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
