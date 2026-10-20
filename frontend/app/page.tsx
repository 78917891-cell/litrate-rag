"use client";

import { useCallback, useEffect, useState } from "react";
import FileUploader from "@/components/FileUploader";
import PaperCard from "@/components/PaperCard";
import { Badge, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { Paper, PaperFacets, PaperFilters } from "@/lib/types";

const SAMPLE_QUESTIONS = [
  "这篇论文的核心创新点是什么？",
  "Figure 3 说明了什么结论？",
  "方法的损失函数是怎么设计的？",
  "消融实验去掉了哪些模块，影响多大？",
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

  const hasFilter = Boolean(filters.q?.trim() || filters.year || filters.venue || filters.author?.trim());

  const patchFilters = (patch: Partial<PaperFilters>) => setFilters((prev) => ({ ...prev, ...patch }));

  return (
    <div className="space-y-5">
      <div className="grid gap-5 lg:grid-cols-[1.15fr_1fr]">
        <Card>
          <SectionTitle
            title="论文库"
            hint={`共 ${papers.length} 篇 · 图 ${totals.figure} · 表 ${totals.table} · 公式 ${totals.formula} · 分块 ${totals.chunk}`}
            right={loading ? <Spinner label="加载中" /> : undefined}
          />
          {error && <ErrorBar message={error} onRetry={() => load(filters)} />}
          {notice && (
            <p className="mb-3 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{notice}</p>
          )}

          <div className="mb-4">
            <FileUploader onUpload={handleUpload} busy={uploading} />
          </div>

          {/* 元数据筛选：年份 / 会议 / 作者 / 关键词 */}
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <input
              value={filters.q ?? ""}
              onChange={(e) => patchFilters({ q: e.target.value })}
              placeholder="搜索标题 / 摘要"
              className="input h-8 max-w-[190px] text-xs"
            />
            <select
              value={filters.year ?? ""}
              onChange={(e) => patchFilters({ year: e.target.value })}
              className="input h-8 max-w-[104px] text-xs"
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
              className="input h-8 max-w-[120px] text-xs"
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
              className="input h-8 max-w-[120px] text-xs"
            />
            {hasFilter && (
              <button
                onClick={() => setFilters({})}
                className="btn-ghost !px-2 !py-1 text-xs"
              >
                清除筛选
              </button>
            )}
            <span className="ml-auto text-[11px] text-ink-400">
              {hasFilter ? `${papers.length} 篇匹配` : `${papers.length} 篇`}
            </span>
          </div>

          {papers.length === 0 && !loading ? (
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
              {[
                ["版面解析", "MinerU / PyMuPDF 拆出章节、正文、插图、表格、公式与页码"],
                ["多模态处理", "插图 → VLM 生成结构化图注；表格 → HTML + 摘要；公式 → LaTeX"],
                ["层级化分块", "按章节语义切子块，保留父块 ID，命中后可向上扩展上下文"],
                ["向量入库", "BGE-M3 稠密向量入 Qdrant，同步建 BM25 稀疏索引"],
                ["混合检索", "稠密 + BM25 双路召回 → RRF 融合 → CrossEncoder 精排"],
                ["生成与溯源", "证据送 VLM/LLM，输出带 [E*] 引用，可跳转到 PDF 对应页"],
              ].map(([t, d], i) => (
                <li key={t} className="flex gap-2.5">
                  <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-md bg-brand-50 text-[11px] font-semibold text-brand-700">
                    {i + 1}
                  </span>
                  <span>
                    <span className="font-medium text-ink-800">{t}</span>
                    <span className="ml-1.5">{d}</span>
                  </span>
                </li>
              ))}
            </ol>
          </Card>

          <Card>
            <SectionTitle title="试试这些问题" hint="到「精读对话」页直接提问" />
            <div className="flex flex-wrap gap-2">
              {SAMPLE_QUESTIONS.map((q) => (
                <Badge key={q} tone="brand">
                  {q}
                </Badge>
              ))}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
