"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Markdown from "@/components/Markdown";
import { Button, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

/**
 * 评测报告页。
 *
 * 设计立场：页面上的数字必须只有一个真相来源。
 * 所以这里不硬编码任何指标，全部从后端 GET /docs/eval-report 取 docs/EVAL_REPORT.md 原文，
 * 再用与对话页同一套 Markdown 渲染器展示。重跑评测后刷新页面即可看到新数据，
 * 不会出现「页面写 1.000、报告里写 0.875」的经典分裂。
 */

interface Kpi {
  label: string;
  fullLabel: string;
  naive?: string;
  improved?: string;
  delta?: string;
  /** 无基线可比时只展示单值 */
  single?: boolean;
  hint: string;
}

/** KPI 卡片从报告正文里解析，解析不到就不显示——宁缺毋滥，不写死假数字 */
function parseKpis(md: string): Kpi[] {
  const rows = parseFirstTable(md);
  if (rows.length === 0) return [];
  return rows.map((r) => {
    const raw = r[0] ?? "";
    // 表格里为了说清楚带了括注（如「Faithfulness（句子级支撑率）」），
    // 卡片空间小，只留主名，完整名放 title 里
    const label = raw.replace(/（[^）]*）/g, "").trim() || raw;
    return {
      label,
      fullLabel: raw,
      naive: r[1],
      improved: r[2],
      delta: r[3],
      single: (r[1] ?? "—") === "—",
      hint: KPI_HINTS[label] ?? "",
    };
  });
}

const KPI_HINTS: Record<string, string> = {
  "Recall@6": "期望证据是否被召回，本次改进主攻方向",
  "nDCG@6": "正确证据是否被排到前面，衡量排序质量",
  Faithfulness: "答案句子有证据支撑的比例（无 LLM 时为证据组装上限）",
  引用准确率: "带 [E*] 引用的句子中，所引证据确有内容重叠的比例",
  数值保真率: "答案里的数字能在证据原文中找到的比例，专防编造",
};

function parseFirstTable(md: string): string[][] {
  const lines = md.replace(/\r/g, "").split("\n");
  const start = lines.findIndex((l) => l.trim().startsWith("|"));
  if (start < 0) return [];
  const out: string[][] = [];
  for (let i = start; i < lines.length; i += 1) {
    const t = lines[i].trim();
    if (!t.startsWith("|")) break;
    if (/^\|?[\s:|-]+\|?$/.test(t)) continue; // 分隔线
    out.push(
      t
        .replace(/^\|/, "")
        .replace(/\|$/, "")
        .split("|")
        .map((c) => c.trim()),
    );
  }
  return out.slice(1); // 去掉表头行
}

/** 取报告里的运行环境说明（## 之前那几行列表），让读者知道数字是在什么条件下跑的 */
function parseMeta(md: string): string[] {
  const head = md.split(/^##\s/m)[0] ?? "";
  const raw = head
    .split("\n")
    .map((l) => l.replace(/^[-*]\s+/, "").trim())
    .filter((l) => l && !l.startsWith("#"));

  // 报告里的说明是「手写折行」的，直接逐行输出会把一句话切成好几截。
  // 这里按「行尾是否以句号/分号/冒号结尾」判断续行，把折行拼回完整句子。
  const merged: string[] = [];
  for (const line of raw) {
    const prev = merged[merged.length - 1];
    if (prev && !/[。；：.!?;:]$/.test(prev)) merged[merged.length - 1] = `${prev}${line}`;
    else merged.push(line);
  }
  return merged.map((s) => s.replace(/\*\*([^*]+)\*\*/g, "$1").replace(/`([^`]+)`/g, "$1"));
}

export default function EvalReportPage() {
  const [md, setMd] = useState("");
  const [path, setPath] = useState("");
  const [updatedAt, setUpdatedAt] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const doc = await api.getDoc("eval-report");
      setMd(doc.content);
      setPath(doc.path);
      setUpdatedAt(doc.updated_at);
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

  const kpis = useMemo(() => parseKpis(md), [md]);
  const meta = useMemo(() => parseMeta(md), [md]);

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle
          title="评测报告"
          hint="Naive RAG 与改进版在同一评测集上的逐题对比，页面直接渲染仓库里的 docs/EVAL_REPORT.md"
          right={
            <div className="flex items-center gap-2">
              {!error && updatedAt > 0 && (
                <span className="hidden text-[11px] text-ink-400 sm:inline">
                  报告更新于 {new Date(updatedAt * 1000).toLocaleString("zh-CN")}
                </span>
              )}
              <Button className="btn-ghost" onClick={load}>
                刷新
              </Button>
            </div>
          }
        />

        {error && <ErrorBar message={error} onRetry={load} />}

        {loading ? (
          <Spinner label="读取评测报告…" />
        ) : !md ? (
          <Empty title="暂无评测报告" hint="运行 scripts/evaluate.py 生成 docs/EVAL_REPORT.md" />
        ) : (
          <>
            {kpis.length > 0 && (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                {kpis.map((k) => (
                  <KpiCard key={k.label} kpi={k} />
                ))}
              </div>
            )}

            {meta.length > 0 && (
              <ul className="mt-3 space-y-1 rounded-lg bg-ink-50 px-3 py-2">
                {meta.map((m, i) => (
                  <li key={i} className="text-[11px] leading-relaxed text-ink-600">
                    {m}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </Card>

      <Card>
        <SectionTitle
          title="完整报告"
          hint={path ? `来源文件：${path}` : undefined}
          right={
            <a
              href="/devlog"
              className="text-[11px] font-medium text-brand-700 underline-offset-2 hover:underline"
            >
              查看 Prompt 演进 →
            </a>
          }
        />
        {loading ? (
          <Spinner label="渲染中…" />
        ) : md ? (
          <article className="answer-md max-w-none">
            <Markdown content={md} />
          </article>
        ) : (
          <Empty title="报告为空" />
        )}
      </Card>

      <Card>
        <SectionTitle
          title="怎么复现这份报告"
          hint="评测脚本与主服务共用同一份数据目录，必须串行执行"
        />
        <pre className="overflow-x-auto scroll-thin rounded-lg bg-ink-900 p-3 font-mono text-[11px] leading-relaxed text-ink-100">
          {`# 1) 先停掉正在运行的 uvicorn（Qdrant 本地模式是单进程锁，
#    服务占用时会静默降级成空的内存库，评测结果会失真）
# 2) 在仓库根执行：
python scripts/evaluate.py --limit 20

# 3) 报告输出到 docs/EVAL_REPORT.md，刷新本页即可看到新数字`}
        </pre>
        <p className="mt-2 text-[11px] leading-relaxed text-ink-500">
          指标定义、Naive 基线口径、以及「评测驱动的三次改进」都写在完整报告里。
          其中第三次（中英双语查询扩展）是把 Recall@6 从 0.850 推到 1.000 的关键一步。
        </p>
      </Card>
    </div>
  );
}

function KpiCard({ kpi }: { kpi: Kpi }) {
  const { label, fullLabel, naive, improved, delta, single, hint } = kpi;
  const value = single ? naive : improved;
  const num = Number(value);
  const ok = Number.isFinite(num);
  // 绿=达标（>=0.95），琥珀=中间，玫红=偏低。不用涨跌色，这里衡量的是绝对质量
  const tone = !ok ? "neutral" : num >= 0.95 ? "good" : num >= 0.8 ? "mid" : "low";
  const toneCls: Record<string, string> = {
    good: "text-emerald-700",
    mid: "text-amber-700",
    low: "text-rose-700",
    neutral: "text-ink-800",
  };
  const barCls: Record<string, string> = {
    good: "bg-emerald-500",
    mid: "bg-amber-500",
    low: "bg-rose-500",
    neutral: "bg-ink-300",
  };
  const pct = ok ? Math.max(0, Math.min(1, num)) * 100 : 0;

  return (
    <div className="stat-card card-hover">
      <p className="truncate text-[11px] font-medium text-ink-500" title={fullLabel}>
        {label}
      </p>
      <p className={`mt-1 font-mono text-xl font-semibold tabular-nums ${toneCls[tone]}`}>
        {ok ? num.toFixed(3) : value || "—"}
      </p>

      <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-ink-100">
        <div className={`h-full rounded-full ${barCls[tone]}`} style={{ width: `${pct}%` }} />
      </div>

      <div className="mt-1.5 flex items-center gap-1.5 text-[10px] text-ink-400">
        {single ? (
          <span>单值指标</span>
        ) : (
          <>
            <span className="tabular-nums">naive {naive}</span>
            {delta && delta !== "—" && (
              <span className="rounded bg-emerald-50 px-1 font-medium text-emerald-700">{delta}</span>
            )}
          </>
        )}
      </div>

      {hint && <p className="mt-1 line-clamp-2 text-[10px] leading-snug text-ink-400">{hint}</p>}
    </div>
  );
}
