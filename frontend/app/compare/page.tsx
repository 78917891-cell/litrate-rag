"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { CompareResponse, Paper } from "@/lib/types";
import { truncate } from "@/lib/format";

export default function ComparePage() {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [result, setResult] = useState<CompareResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setPapers(await api.listPapers());
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const toggle = (id: string) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const run = async () => {
    if (selected.length < 1) return;
    setBusy(true);
    setError("");
    try {
      setResult(await api.compare(selected));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle
          title="选择要对比的论文"
          hint="建议 2~4 篇，会自动抽取创新点/方法/数据集/指标"
          right={
            <button className="btn-primary" disabled={busy || selected.length < 1} onClick={run}>
              {busy ? "生成中…" : `生成对比（${selected.length}）`}
            </button>
          }
        />
        {error && <ErrorBar message={error} onRetry={load} />}
        {papers.length === 0 ? (
          <p className="text-xs text-ink-500">还没有论文，先去论文库上传</p>
        ) : (
          <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {papers.map((p) => {
              const active = selected.includes(p.paper_id);
              return (
                <label
                  key={p.paper_id}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2.5 transition ${
                    active ? "border-brand-300 bg-brand-50/60" : "border-ink-200 bg-white hover:bg-ink-50"
                  }`}
                >
                  <input
                    type="checkbox"
                    className="mt-0.5 accent-brand-600"
                    checked={active}
                    onChange={() => toggle(p.paper_id)}
                    disabled={p.status !== "ready"}
                  />
                  <span className="min-w-0">
                    <span className="block truncate text-xs font-medium text-ink-900">
                      {truncate(p.title, 70)}
                    </span>
                    <span className="text-[11px] text-ink-500">
                      {p.status === "ready" ? `${p.n_figure} 图 · ${p.n_table} 表` : p.status}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        )}
      </Card>

      {busy && (
        <Card>
          <Spinner label="正在检索各论文并生成对比…" />
        </Card>
      )}

      {result && !busy && (
        <>
          {result.degraded && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
              降级模式：未配置 LLM_API_KEY，指标来自表格正则提取，非模型归纳。
            </div>
          )}

          {result.summary && (
            <Card>
              <SectionTitle title="跨论文结论" />
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-700">{result.summary}</p>
            </Card>
          )}

          <Card padded={false} className="overflow-x-auto">
            <table className="w-full min-w-[640px] border-collapse text-sm">
              <thead>
                <tr className="bg-ink-50">
                  {result.columns.map((c) => (
                    <th key={c} className="border-b border-ink-200 px-3 py-2.5 text-left text-xs font-semibold text-ink-700">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.rows.map((row, i) => (
                  <tr key={i} className="align-top">
                    <td className="border-b border-ink-100 px-3 py-2.5 text-xs font-medium text-ink-900">
                      {row["对比维度"]}
                    </td>
                    {result.columns.slice(1).map((c) => (
                      <td key={c} className="border-b border-ink-100 px-3 py-2.5 text-xs leading-relaxed text-ink-700">
                        {row[c] || "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>

          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {result.cards.map((card) => (
              <div key={card.paper_id} className="card animate-fadeUp p-4">
                <div className="mb-2">
                  <p className="text-sm font-semibold text-ink-900">{truncate(card.title, 80)}</p>
                  <p className="text-[11px] text-ink-500">
                    {[card.venue, card.year].filter(Boolean).join(" · ") || "—"}
                  </p>
                </div>
                <dl className="space-y-1.5 text-xs">
                  {[
                    ["核心创新点", card.innovation],
                    ["方法要点", card.method],
                    ["数据集", card.dataset],
                    ["主要指标", card.metrics],
                  ].map(([k, v]) => (
                    <div key={k}>
                      <dt className="text-[11px] font-medium text-ink-500">{k}</dt>
                      <dd className="leading-relaxed text-ink-800">{v || "证据中未提及"}</dd>
                    </div>
                  ))}
                </dl>
                {card.contributions.length > 0 && (
                  <ul className="mt-2 space-y-1 border-t border-ink-100 pt-2">
                    {card.contributions.map((c, i) => (
                      <li key={i} className="flex gap-1.5 text-[11px] text-ink-700">
                        <Badge tone="brand">{i + 1}</Badge>
                        <span>{c}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      {!result && !busy && <Empty title="选择论文后生成对比" hint="对比结果会落到下面的对比表格与卡片里" />}
    </div>
  );
}
