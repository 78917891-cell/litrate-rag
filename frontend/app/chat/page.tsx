"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import ConflictCard from "@/components/ConflictCard";
import EvidenceCard from "@/components/EvidenceCard";
import FeedbackBar from "@/components/FeedbackBar";
import Markdown from "@/components/Markdown";
import TracePanel from "@/components/TracePanel";
import { Badge, Card, Empty, ErrorBar, SectionTitle, Spinner } from "@/components/ui";
import { API_BASE, api, pdfFileUrl } from "@/lib/api";
import { postSSE } from "@/lib/sse";
import type {
  Citation,
  ConflictNote,
  Evidence,
  Paper,
  Preset,
  RetrievalTrace,
  Session,
  SessionDetail,
  StageInfo,
} from "@/lib/types";

interface Msg {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  evidences: Evidence[];
  stages: StageInfo[];
  rewritten?: string;
  trace?: RetrievalTrace;
  conflicts?: ConflictNote[];
  degraded?: boolean;
  degradedReason?: string;
  streaming?: boolean;
  error?: string;
}

const QUICK = [
  "这篇论文的核心创新点是什么？",
  "方法部分的网络结构是怎样的？",
  "Figure 1 展示了什么？",
  "消融实验去掉了哪些模块？",
  "损失函数怎么定义的？",
  "这篇论文和同类方法相比优势在哪？",
];

const STAGE_LABEL: Record<string, string> = {
  query_rewrite: "查询改写",
  query_expand: "双语扩展",
  dense_recall: "稠密召回",
  bm25_recall: "BM25 召回",
  rrf_fusion: "RRF 融合",
  rerank: "精排",
  evidence: "证据组装",
  vlm_figure: "VLM 读图",
  generate: "生成回答",
};

export default function ChatPage() {
  return (
    <Suspense fallback={<div className="grid place-items-center py-24"><Spinner label="加载中" /></div>}>
      <ChatInner />
    </Suspense>
  );
}

function ChatInner() {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [activeStages, setActiveStages] = useState<StageInfo[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [sessionId, setSessionId] = useState("");
  const [presets, setPresets] = useState<Preset[]>([]);
  const [exportOpen, setExportOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    try {
      const list = await api.listPapers();
      setPapers(list);
      const ready = list.filter((p) => p.status === "ready").map((p) => p.paper_id);
      setSelected((prev) => (prev.length ? prev : ready.slice(0, 1)));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      setSessions(await api.listSessions());
    } catch {
      /* 会话列表加载失败不阻塞主流程 */
    }
  }, []);

  const loadPresets = useCallback(async () => {
    try {
      setPresets(await api.presets());
    } catch {
      /* 预设模板加载失败不影响普通问答 */
    }
  }, []);

  const loadSession = useCallback(async (id: string) => {
    try {
      const detail: SessionDetail = await api.getSession(id);
      setSessionId(detail.session_id);
      setMessages(
        detail.messages.map((m, i) => ({
          id: `${m.message_id}-${i}`,
          role: m.role,
          content: m.content,
          citations: m.citations ?? [],
          evidences: m.evidences ?? [],
          stages: [],
        })),
      );
      if (detail.paper_ids.length) setSelected(detail.paper_ids);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  const startNewChat = useCallback(() => {
    setSessionId("");
    setMessages([]);
    setActiveStages([]);
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const urlPaper = params.get("paper");
    const urlSession = params.get("session");
    // 首页「试试这些问题」会把示例问题带进来，预填输入框，用户确认后即可发送
    const urlQuestion = params.get("q");
    if (urlQuestion) setInput(urlQuestion);
    load().then(() => {
      if (urlPaper) setSelected([urlPaper]);
      if (urlSession) void loadSession(urlSession);
    });
    void loadSessions();
    void loadPresets();
  }, [load, loadSessions, loadSession, loadPresets]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  const togglePaper = (id: string) => {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const openCitation = (c: Citation) => {
    if (c.paper_id) window.open(pdfFileUrl(c.paper_id, c.page), "_blank");
  };

  const send = async (question: string, preset?: string) => {
    if (!question.trim() || busy) return;
    // 历史上下文交由后端统一管理（锚定首轮 + 最近 N 轮 + token 预算），
    // 前端不再自行截断，避免与后端的上下文窗口策略不一致。
    const history: { role: "user" | "assistant"; content: string }[] = [];

    const userMsg: Msg = {
      id: `u-${Date.now()}`,
      role: "user",
      content: question,
      citations: [],
      evidences: [],
      stages: [],
    };
    const assistId = `a-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      userMsg,
      { id: assistId, role: "assistant", content: "", citations: [], evidences: [], stages: [], streaming: true },
    ]);
    setInput("");
    setBusy(true);
    setActiveStages([]);

    const controller = new AbortController();
    abortRef.current = controller;

    const patch = (fn: (m: Msg) => Msg) =>
      setMessages((prev) => prev.map((m) => (m.id === assistId ? fn(m) : m)));

    await postSSE(
      `${API_BASE}/chat/stream`,
      { question, paper_ids: selected, session_id: sessionId, history, preset },
      (ev) => {
        const data = ev.data as Record<string, unknown>;
        if (ev.event === "meta") {
          // 后端可能自动建档，拿到 session_id 后记住它，后续轮次都挂到同一会话
          if (typeof data.session_id === "string" && data.session_id) {
            setSessionId(data.session_id);
          }
          patch((m) => ({
            ...m,
            evidences: (data.evidences as Evidence[]) ?? [],
            stages: (data.stages as StageInfo[]) ?? [],
            rewritten: data.rewritten as string,
            trace: (data.trace as RetrievalTrace) ?? undefined,
            conflicts: (data.conflicts as ConflictNote[]) ?? [],
            degraded: data.degraded as boolean,
            degradedReason: data.degraded_reason as string,
          }));
          setActiveStages((data.stages as StageInfo[]) ?? []);
        } else if (ev.event === "delta") {
          patch((m) => ({ ...m, content: m.content + ((data.text as string) ?? "") }));
        } else if (ev.event === "done") {
          patch((m) => ({
            ...m,
            citations: (data.citations as Citation[]) ?? [],
            stages: (data.stages as StageInfo[]) ?? [],
            streaming: false,
          }));
          setActiveStages((data.stages as StageInfo[]) ?? []);
        } else if (ev.event === "error") {
          patch((m) => ({ ...m, streaming: false, error: (data.message as string) ?? "请求失败" }));
        }
      },
      controller.signal,
    );

    // 流式通道异常时，回退到非流式接口，保证用户一定拿到答案
    setMessages((prev) => {
      const target = prev.find((m) => m.id === assistId);
      if (target && target.error) {
        api
          .ask({ question, paper_ids: selected, history, session_id: sessionId, preset })
          .then((r) => {
            if (r.session_id) setSessionId(r.session_id);
            return setMessages((cur) =>
              cur.map((m) =>
                m.id === assistId
                  ? {
                      ...m,
                      content: r.answer,
                      citations: r.citations,
                      evidences: r.evidences,
                      stages: r.stages,
                      rewritten: r.rewritten_query,
                      trace: r.trace,
                      conflicts: r.conflicts ?? [],
                      degraded: r.degraded,
                      degradedReason: r.degraded_reason,
                      streaming: false,
                      error: "",
                    }
                  : m,
              ),
            );
          })
          .catch((e) =>
            setMessages((cur) =>
              cur.map((m) => (m.id === assistId ? { ...m, error: (e as Error).message } : m)),
            ),
          );
      }
      return prev;
    });

    setBusy(false);
    void loadSessions();  // 新会话已建档，刷新左侧历史列表
  };

  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
  const evidences = lastAssistant?.evidences ?? [];
  const trace = lastAssistant?.trace ?? null;

  // ---------------------------------------------------------------- 导出
  const downloadBlob = (blob: Blob, filename: string) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const buildMarkdown = () => {
    const lines = ["# Literag 研读笔记", ""];
    for (const m of messages) {
      lines.push(m.role === "user" ? "## 问题" : "## 回答", "", m.content, "");
    }
    return lines.join("\n");
  };

  const exportMarkdown = () => {
    downloadBlob(new Blob([buildMarkdown()], { type: "text/markdown" }), "literag-notes.md");
  };

  const exportWord = async () => {
    try {
      const blob = await api.exportDocx({
        title: "Literag 研读笔记",
        messages: messages.map((m) => ({ role: m.role, content: m.content })),
      });
      downloadBlob(blob, "literag-notes.docx");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const exportPdf = () => window.print();

  return (
    <div className="grid gap-4 lg:grid-cols-[240px_1fr_360px] print:grid-cols-1">
      <Card className="h-fit print:hidden">
        <SectionTitle
          title="会话"
          right={
            <button
              onClick={startNewChat}
              className="rounded-md bg-brand-50 px-2 py-1 text-[11px] text-brand-700 hover:bg-brand-100"
            >
              + 新对话
            </button>
          }
        />
        {sessions.length === 0 ? (
          <p className="mb-3 text-xs text-ink-500">还没有历史会话，提问后自动保存</p>
        ) : (
          <div className="mb-3 max-h-52 space-y-1 overflow-auto scroll-thin">
            {sessions.map((s) => (
              <div
                key={s.session_id}
                className={`group flex cursor-pointer items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs hover:bg-ink-50 ${
                  s.session_id === sessionId ? "bg-brand-50 text-brand-700" : "text-ink-700"
                }`}
                onClick={() => void loadSession(s.session_id)}
              >
                <span className="min-w-0 flex-1 truncate" title={s.title}>
                  {s.title || "未命名会话"}
                </span>
                <span className="shrink-0 text-[10px] text-ink-400">{s.message_count}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    void api.deleteSession(s.session_id).then(() => {
                      if (s.session_id === sessionId) startNewChat();
                      void loadSessions();
                    });
                  }}
                  className="shrink-0 text-[10px] text-ink-300 opacity-0 transition-opacity hover:text-red-500 group-hover:opacity-100"
                  title="删除会话"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        )}

        <SectionTitle title="检索范围" hint="留空则全库检索" />
        {papers.length === 0 ? (
          <p className="text-xs text-ink-500">还没有论文，先去论文库上传</p>
        ) : (
          <div className="space-y-1.5">
            {papers.map((p) => (
              <label
                key={p.paper_id}
                className="flex cursor-pointer items-start gap-2 rounded-lg px-2 py-1.5 hover:bg-ink-50"
              >
                <input
                  type="checkbox"
                  className="mt-0.5 accent-brand-600"
                  checked={selected.includes(p.paper_id)}
                  onChange={() => togglePaper(p.paper_id)}
                  disabled={p.status !== "ready"}
                />
                <span className="min-w-0">
                  <span className="block truncate text-xs font-medium text-ink-800">{p.title}</span>
                  <span className="text-[11px] text-ink-500">
                    {p.status === "ready" ? `图${p.n_figure} 表${p.n_table}` : p.status}
                  </span>
                </span>
              </label>
            ))}
          </div>
        )}

        <div className="mt-4 border-t border-ink-100 pt-3">
          <p className="mb-2 text-xs font-semibold text-ink-800">研读模板</p>
          <div className="flex flex-col gap-1.5">
            {presets.length === 0 ? (
              <span className="text-[11px] text-ink-400">加载中…</span>
            ) : (
              presets.map((p) => (
                <button
                  key={p.id}
                  onClick={() => send(p.prompt, p.id)}
                  disabled={busy}
                  title={p.hint}
                  className="group flex items-baseline justify-between gap-2 rounded-xl border border-ink-200/70 bg-white px-3 py-2 text-left transition hover:border-brand-300 hover:bg-brand-50/60 disabled:opacity-50"
                >
                  <span className="text-[12px] font-medium text-ink-800 group-hover:text-brand-700">{p.label}</span>
                  <span className="shrink-0 text-[10px] text-ink-400">{p.hint}</span>
                </button>
              ))
            )}
          </div>
        </div>

        <div className="mt-4 border-t border-ink-100 pt-3">
          <p className="mb-2 text-xs font-semibold text-ink-800">快捷提问</p>
          <div className="flex flex-wrap gap-1.5">
            {QUICK.map((q) => (
              <button
                key={q}
                onClick={() => send(q)}
                disabled={busy}
                className="rounded-full bg-brand-50 px-2.5 py-1 text-[11px] text-brand-700 ring-1 ring-inset ring-brand-100 transition hover:bg-brand-100 disabled:opacity-50"
              >
                {q}
              </button>
            ))}
          </div>
        </div>
      </Card>

      <Card padded={false} className="flex min-h-[420px] flex-col overflow-hidden lg:h-[calc(100vh-140px)] print:h-auto print:overflow-visible">
        <div className="flex items-center justify-between border-b border-ink-100 bg-gradient-to-r from-brand-50/70 to-white px-4 py-2.5 print:hidden">
          <span className="flex items-center gap-2 text-xs font-semibold text-ink-800">
            <span className="grid h-5 w-5 place-items-center rounded-md bg-gradient-to-br from-brand-500 to-brand-700 text-[10px] font-bold text-white">L</span>
            研读对话
          </span>
          <div className="relative">
            <button
              onClick={() => setExportOpen((v) => !v)}
              className="rounded-lg border border-ink-200/70 bg-white px-2.5 py-1 text-xs font-medium text-ink-700 transition hover:border-brand-200 hover:bg-brand-50"
            >
              导出 ▾
            </button>
            {exportOpen && (
              <div className="absolute right-0 z-20 mt-1 w-40 overflow-hidden rounded-xl border border-ink-200/70 bg-white shadow-pop">
                {(
                  [
                    { label: "Markdown (.md)", fn: exportMarkdown },
                    { label: "Word (.docx)", fn: exportWord },
                    { label: "PDF（打印）", fn: exportPdf },
                  ] as const
                ).map((it) => (
                  <button
                    key={it.label}
                    onClick={() => {
                      setExportOpen(false);
                      it.fn();
                    }}
                    className="block w-full px-3 py-2 text-left text-xs text-ink-700 hover:bg-brand-50"
                  >
                    {it.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
        <div ref={scrollRef} className="flex-1 space-y-4 overflow-auto scroll-thin p-4">
          {messages.length === 0 && (
            <div className="grid h-full place-items-center">
              <Empty
                title="选择论文后开始精读"
                hint="支持图表问答、跨文献提问，回答会带上可跳转的引用标签"
              />
            </div>
          )}

          {messages.map((m, i) => {
            // 反馈要能归档到"是哪一问"，取该回答上方最近的一条用户提问
            const questionFor = (idx: number) => {
              for (let j = idx - 1; j >= 0; j--) {
                if (messages[j].role === "user") return messages[j].content;
              }
              return "";
            };
            return m.role === "user" ? (
              <div key={m.id} className="flex justify-end">
                <div
                  className="max-w-[80%] rounded-2xl rounded-br-md px-4 py-2.5 text-sm leading-relaxed text-white shadow-float"
                  style={{ backgroundImage: "var(--brand-gradient)" }}
                >
                  {m.content}
                </div>
              </div>
            ) : (
              <div key={m.id} className="animate-fadeUp">
                <div className="rounded-2xl border border-ink-200/70 border-l-[3px] border-l-brand-400 bg-white p-4 shadow-card">
                  <div className="mb-2.5 flex items-center gap-1.5 border-b border-ink-100 pb-2">
                    <span className="grid h-5 w-5 place-items-center rounded-md bg-gradient-to-br from-brand-500 to-brand-700 text-[10px] font-bold text-white">
                      L
                    </span>
                    <span className="text-[11px] font-semibold text-ink-600">Literag · 带引用回答</span>
                  </div>
                  {m.rewritten && m.rewritten !== "" && (
                    <p className="mb-2 truncate text-[11px] text-ink-500">
                      改写查询：{m.rewritten}
                    </p>
                  )}
                  {m.degraded && (
                    <div className="mb-2 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
                      降级模式：{m.degradedReason || "未配置 LLM_API_KEY"}
                    </div>
                  )}
                  {m.error && <ErrorBar message={m.error} />}
                  {m.conflicts && m.conflicts.length > 0 && (
                    <ConflictCard
                      conflicts={m.conflicts}
                      onJump={(paperId, page) => window.open(pdfFileUrl(paperId, page), "_blank")}
                    />
                  )}
                  {m.streaming && m.content === "" ? (
                    <div className="flex items-center gap-2 text-xs text-ink-500">
                      <span className="h-1.5 w-1.5 animate-blink rounded-full bg-brand-500" />
                      检索证据并生成中…
                    </div>
                  ) : (
                    <Markdown content={m.content} citations={m.citations} onCite={openCitation} />
                  )}
                  {m.streaming && m.content !== "" && (
                    <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-blink rounded-sm bg-brand-500 align-middle" />
                  )}
                  {!m.streaming && !m.error && m.content && (
                    <FeedbackBar
                      messageId={m.id}
                      sessionId={sessionId}
                      question={questionFor(i)}
                      answer={m.content}
                      paperIds={selected}
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>

        <div className="border-t border-ink-200/70 bg-ink-50/60 p-3.5 print:hidden">
          {error && <ErrorBar message={error} onRetry={load} />}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              send(input);
            }}
            className="flex items-end gap-2"
          >
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send(input);
                }
              }}
              rows={2}
              placeholder="例如：Figure 3 说明了什么结论？（Enter 发送，Shift+Enter 换行）"
              className="input resize-none"
            />
            <button type="submit" className="btn-primary h-[52px]" disabled={busy || !input.trim()}>
              {busy ? "生成中…" : "发送"}
            </button>
            {busy && (
              <button
                type="button"
                className="btn-ghost h-[52px]"
                onClick={() => abortRef.current?.abort()}
              >
                停止
              </button>
            )}
          </form>
        </div>
      </Card>

      <Card className="h-fit overflow-auto scroll-thin lg:max-h-[calc(100vh-140px)] print:hidden">
        <SectionTitle
          title="证据与链路"
          hint="回答右侧的编号标签对应这里的证据块"
          right={
            activeStages.length > 0 ? (
              <Badge tone="slate">{activeStages.reduce((a, s) => a + s.elapsed_ms, 0)} ms</Badge>
            ) : undefined
          }
        />

        {activeStages.length > 0 && (
          <div className="mb-3 space-y-1 rounded-lg bg-ink-50 p-2.5">
            {activeStages.map((s) => (
              <div key={s.name} className="flex items-center gap-2 text-[11px]">
                <span className="w-16 shrink-0 text-ink-600">{STAGE_LABEL[s.name] ?? s.name}</span>
                <span className="h-1 flex-1 overflow-hidden rounded-full bg-ink-200">
                  <span
                    className="block h-1 rounded-full bg-brand-400"
                    style={{ width: `${Math.min(100, s.elapsed_ms / 8)}%` }}
                  />
                </span>
                <span className="w-12 shrink-0 text-right text-ink-500">{s.elapsed_ms}ms</span>
              </div>
            ))}
          </div>
        )}

        {trace && (
          <div className="mb-3">
            <TracePanel trace={trace} />
          </div>
        )}

        {evidences.length === 0 ? (
          <Empty title="暂无证据" hint="提问后会展示命中的正文/插图/表格/公式" />
        ) : (
          <div className="space-y-2.5">
            {evidences.map((ev) => (
              <EvidenceCard key={ev.evidence_id} evidence={ev} onJump={(e) => {
                window.open(pdfFileUrl(e.paper_id, e.page), "_blank");
              }} />
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
