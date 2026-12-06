"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import FileUploader from "@/components/FileUploader";
import PaperCard from "@/components/PaperCard";
import { Card, Empty, ErrorBar, PaperCardSkeleton, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { Paper, PaperFacets, PaperFilters } from "@/lib/types";

const SAMPLE_QUESTIONS = [
  "这篇论文的核心创新点是什么？",
  "Figure 3 说明了什么结论？",
  "方法的损失函数是怎么设计的？",
  "消融实验去掉了哪些模块，影响多大？",
];

const PIPELINE = [
  ["版面解析", "MinerU / PyMuPDF 拆出章节、正文、插图、表格、公式与页码"],
  ["多模态处理", "插图 → VLM 生成结构化图注；表格 → HTML + 摘要；公式 → LaTeX"],
  ["层级化分块", "按章节语义切子块，保留父块 ID，命中后可向上扩展上下文"],
  ["向量入库", "BGE-M3 稠密向量入 Qdrant，同步建 BM25 稀疏索引"],
  ["混合检索", "稠密 + BM25 双路召回 → RRF 融合 → CrossEncoder 精排"],
  ["生成与溯源", "证据送 VLM/LLM，输出带 [E*] 引用，可跳转到 PDF 对应页"],
];

const EMPTY_FILTERS: PaperFilters = {};

export default function LibraryPage() {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [filters, setFilters] = useState<PaperFilters>(EMPTY_FILTERS);
  const [facets, setFacets] = useState<PaperFacets>({ years: [], venues: [] });

  const load = useCallback(async (f: PaperFilters = {}) => {
    try {
      setPapers(await api.listPapers(f));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void api.paperFacets().then(setFacets).catch(() => {
      /* 筛选选项加载失败不影响主列表 */
    });
  }, []);

  // 筛选条件变化后防抖重查（关键词输入时不必每个字符都请求）
  useEffect(() => {
    const timer = setTimeout(() => void load(filters), 250);
    return () => clearTimeout(timer);
  }, [filters, load]);

  // 入库期间自动轮询状态（沿用当前筛选条件）
  useEffect(() => {
    const hasBusy = papers.some((p) => ["pending", "parsing", "embedding"].includes(p.status));
    if (!hasBusy) return;
    const timer = setInterval(() => void load(filters), 2500);
    return () => clearInterval(timer);
  }, [papers, load, filters]);

  const handleUpload = async (files: File[]) => {
    setUploading(true);
    setNotice("");
    try {
      const res = await api.upload(files);
      const rejected = res.rejected.length
        ? `，${res.rejected.length} 个被拒绝（${res.rejected.map((r) => r.reason).join("；")}）`
        : "";
      const reused = res.accepted.filter((a) => a.reused);
      const reusedNote = reused.length
        ? `；${reused.length} 篇与库中论文内容相同，已直接复用（秒级加载，未重复解析）`
        : "";
      setNotice(`已接收 ${res.accepted.length} 篇${rejected}${reusedNote}，后台正在入库`);
      await load(filters);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm("确认删除这篇论文及其向量？此操作不可恢复。")) return;
    try {
      await api.deletePaper(id);
      await load(filters);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const handleReingest = async (id: string) => {
    try {
      await api.reingest(id);
      await load(filters);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const handleBibtex = async (id: string) => {
    try {
      const bib = await api.bibtex(id);
      const blob = new Blob([bib], { type: "application/x-bibtex" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${id}.bib`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const totals = papers.reduce(
    (acc, p) => ({
      figure: acc.figure + p.n_figure,
      table: acc.table + p.n_table,
      formula: acc.formula + p.n_formula,
      chunk: acc.chunk + p.n_chunk,
    }),
    { figure: 0, table: 0, formula: 0, chunk: 0 },
  );

  const stats = [
    { label: "已入库论文", value: papers.length, hint: "可检索文献", tone: "from-brand-500 to-brand-700" },
    { label: "插图", value: totals.figure, hint: "VLM 结构化图注", tone: "from-violet-500 to-violet-700" },
    { label: "表格", value: totals.table, hint: "HTML + 摘要", tone: "from-sky-500 to-sky-700" },
    { label: "公式", value: totals.formula, hint: "LaTeX + 符号释义", tone: "from-emerald-500 to-emerald-700" },
  ];

  const hasFilter = Boolean(filters.q?.trim() || filters.year || filters.venue || filters.author?.trim());

  const patchFilters = (patch: Partial<PaperFilters>) => setFilters((prev) => ({ ...prev, ...patch }));

  return (
    <div className="space-y-6">
      {/* 主视觉：一句话说清产品价值，给出最常用两个入口 */}
      <section className="page-hero px-6 py-7 sm:px-8 sm:py-8">
        <div className="relative z-10 flex flex-col gap-7 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-2xl">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/30 bg-white/15 px-3 py-1 text-[11px] font-medium tracking-wide text-white backdrop-blur-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />
              AI 研读工作台 · 每个回答都能回到原文
            </span>
            <h1 className="mt-4 text-[26px] font-semibold leading-tight tracking-tight text-white sm:text-[30px]">
              把论文读成 <span className="text-blue-100">可追溯</span> 的答案
            </h1>
            <p className="mt-3 max-w-xl text-[13px] leading-relaxed text-blue-50/90">
              上传 PDF → 自动解析图表与公式 → 混合检索与精排 → 带 [E*] 引用逐页溯源。
              图表问答、跨论文对比、Bad Case 复盘，整条链路可解释、可复盘。
            </p>
            <div className="mt-5 flex flex-wrap items-center gap-2.5">
              <Link
                href="/chat"
                className="inline-flex items-center gap-1.5 rounded-xl bg-white px-4 py-2.5 text-[13px] font-semibold text-brand-700 shadow-pop transition hover:-translate-y-0.5 hover:bg-blue-50"
              >
                开始精读对话
                <span aria-hidden>→</span>
              </Link>
              <button
                onClick={() => document.getElementById("upload-zone")?.scrollIntoView({ behavior: "smooth", block: "center" })}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/50 bg-white/10 px-4 py-2.5 text-[13px] font-medium text-white transition hover:bg-white/20"
              >
                上传论文 PDF
              </button>
            </div>
          </div>

          {/* 装饰性证据卡：把「引用溯源」这个卖点直接画出来 */}
          <div className="hidden w-[300px] shrink-0 lg:block">
            <div className="animate-floaty rounded-2xl border border-white/40 bg-white/15 p-4 shadow-pop backdrop-blur-md">
              <div className="flex items-center gap-2">
                <span className="grid h-6 w-6 place-items-center rounded-lg bg-white/25 text-[11px] font-bold text-white">E</span>
                <p className="text-[11px] font-semibold tracking-wide text-white">本次回答的证据</p>
                <span className="ml-auto rounded-full bg-emerald-300/90 px-2 py-0.5 text-[10px] font-semibold text-emerald-950">可溯源</span>
              </div>
              <div className="mt-3 space-y-2">
                {[
                  ["E1", "正文 · 第 4 页", "方法章节的网络结构描述"],
                  ["E2", "Figure 3 · 第 6 页", "消融实验的精度对比曲线"],
                  ["E3", "Table 2 · 第 7 页", "与同类方法的指标差异"],
                ].map(([id, loc, desc]) => (
                  <div key={id} className="flex items-start gap-2 rounded-xl bg-white/15 px-2.5 py-2">
                    <span className="mt-0.5 rounded-md bg-white px-1.5 py-0.5 text-[10px] font-bold text-brand-700">{id}</span>
                    <div className="min-w-0">
                      <p className="text-[10px] font-medium text-white/80">{loc}</p>
                      <p className="truncate text-[11px] text-white">{desc}</p>
                    </div>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-center text-[10px] text-blue-50/90">点击引用标签即可跳回 PDF 对应页 ↗</p>
            </div>
          </div>
        </div>
      </section>

      {/* 关键指标：一眼看清知识库规模 */}
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {stats.map((s) => (
          <div key={s.label} className="stat-card animate-fadeUp">
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-medium text-ink-500">{s.label}</p>
              <span className={`h-2 w-2 rounded-full bg-gradient-to-br ${s.tone}`} />
            </div>
            <p className="stat-value mt-2">
              {s.value}
              <span className="ml-1 text-xs font-normal text-ink-400">项</span>
            </p>
            <p className="mt-0.5 text-[11px] text-ink-400">{s.hint}</p>
          </div>
        ))}
      </section>

      <div className="grid gap-5 lg:grid-cols-[1.15fr_1fr]">
        <Card>
          <SectionTitle
            title="论文库"
            hint={`共 ${papers.length} 篇 · 分块 ${totals.chunk} · 上传后自动完成解析与入库`}
            right={loading ? <Spinner label="加载中" /> : undefined}
          />
          {error && <ErrorBar message={error} onRetry={() => load(filters)} />}
          {notice && (
            <p className="mb-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs leading-relaxed text-emerald-700">
              {notice}
            </p>
          )}

          <div id="upload-zone" className="mb-5 scroll-mt-24">
            <FileUploader onUpload={handleUpload} busy={uploading} />
          </div>

          {/* 元数据筛选：年份 / 会议 / 作者 / 关键词 */}
          <div className="mb-4 flex flex-wrap items-center gap-2 rounded-xl bg-ink-50/80 p-2.5">
            <input
              value={filters.q ?? ""}
              onChange={(e) => patchFilters({ q: e.target.value })}
              placeholder="搜索标题 / 摘要"
              className="input h-8 max-w-[190px] bg-white text-xs"
            />
            <select
              value={filters.year ?? ""}
              onChange={(e) => patchFilters({ year: e.target.value })}
              className="input h-8 max-w-[112px] bg-white text-xs"
            >
              <option value="">全部年份</option>
              {facets.years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
            <select
              value={filters.venue ?? ""}
              onChange={(e) => patchFilters({ venue: e.target.value })}
              className="input h-8 max-w-[128px] bg-white text-xs"
            >
              <option value="">全部会议</option>
              {facets.venues.map((v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
            </select>
            <input
              value={filters.author ?? ""}
              onChange={(e) => patchFilters({ author: e.target.value })}
              placeholder="作者"
              className="input h-8 max-w-[120px] bg-white text-xs"
            />
            {hasFilter && (
              <button onClick={() => setFilters({})} className="btn-ghost !px-2.5 !py-1 text-xs">
                清除筛选
              </button>
            )}
            <span className="ml-auto pr-1 text-[11px] text-ink-400">
              {hasFilter ? `${papers.length} 篇匹配` : `${papers.length} 篇`}
            </span>
          </div>

          {loading && papers.length === 0 ? (
            <div className="grid gap-3 md:grid-cols-2">
              <PaperCardSkeleton />
              <PaperCardSkeleton />
            </div>
          ) : papers.length === 0 ? (
            <Empty
              title={hasFilter ? "没有匹配的论文" : "还没有论文"}
              hint={
                hasFilter
                  ? "试着放宽筛选条件，或清除筛选查看全部论文"
                  : "上传 2~3 篇带复杂图表的 CV/ML 顶会论文，即可体验图表问答与横向对比"
              }
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {papers.map((p) => (
                <PaperCard key={p.paper_id} paper={p} onDelete={handleDelete} onReingest={handleReingest} onBibtex={handleBibtex} />
              ))}
            </div>
          )}
        </Card>

        <div className="space-y-5">
          <Card>
            <SectionTitle title="这条管线在做什么" hint="每一步都可在开发日志页复盘" />
            <ol className="space-y-2.5 text-xs text-ink-600">
              {PIPELINE.map(([t, d], i) => (
                <li key={t} className="flex gap-2.5 rounded-xl px-2 py-1.5 transition hover:bg-brand-50/60">
                  <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md bg-gradient-to-br from-brand-500 to-brand-700 text-[11px] font-semibold text-white">
                    {i + 1}
                  </span>
                  <span className="leading-relaxed">
                    <span className="font-semibold text-ink-800">{t}</span>
                    <span className="ml-1.5">{d}</span>
                  </span>
                </li>
              ))}
            </ol>
          </Card>

          <Card>
            <SectionTitle title="试试这些问题" hint="点击直达精读对话，问题自动填好" />
            <div className="flex flex-col gap-2">
              {SAMPLE_QUESTIONS.map((q, i) => (
                <Link
                  key={q}
                  href={`/chat?q=${encodeURIComponent(q)}`}
                  className="group flex items-center gap-2.5 rounded-xl border border-ink-200/70 bg-white px-3 py-2.5 text-xs text-ink-700 transition hover:-translate-y-0.5 hover:border-brand-200 hover:bg-brand-50/60 hover:text-brand-700"
                >
                  <span className="grid h-5 w-5 shrink-0 place-items-center rounded-md bg-brand-50 text-[10px] font-semibold text-brand-600 group-hover:bg-white">
                    {i + 1}
                  </span>
                  <span className="flex-1">{q}</span>
                  <span className="text-ink-300 transition group-hover:translate-x-0.5 group-hover:text-brand-600" aria-hidden>→</span>
                </Link>
              ))}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
