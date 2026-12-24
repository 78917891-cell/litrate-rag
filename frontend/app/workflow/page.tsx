"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Card, ErrorBar, SectionTitle } from "@/components/ui";
import { api, type WorkflowIntakeState, type WorkflowPreset } from "@/lib/api";

interface ChatLine {
  role: "user" | "assistant";
  content: string;
}

function parseSections(markdown: string): Array<{ heading: string; body: string }> {
  const parts = markdown.split(/^## /m).map((s) => s.trim()).filter(Boolean);
  if (!parts.length) return [];
  return parts.map((part, index) => {
    const [first, ...rest] = part.split("\n");
    return index === 0 && !first.includes("标题")
      ? { heading: first.replace(/^#\s*/, ""), body: rest.join("\n").trim() }
      : { heading: first, body: rest.join("\n").trim() };
  });
}

export default function WorkflowPage() {
  const [presets, setPresets] = useState<WorkflowPreset[]>([]);
  const [stage, setStage] = useState("literature-review");
  const [chat, setChat] = useState<ChatLine[]>([
    { role: "assistant", content: "选择上方阶段或直接在下方聊天里提交研究问题与稿件要求；我只追问缺失的必要决策。" },
  ]);
  const [message, setMessage] = useState("");
  const [intake, setIntake] = useState<Record<string, unknown>>({});
  const [intakeState, setIntakeState] = useState<WorkflowIntakeState | null>(null);
  const [sections, setSections] = useState(
    "# 示例稿件\n\n## 摘要\n本文基于 [E1] 的原文证据给出一个可核查的描述性结论。\n\n## 结果\n[E1] 报告了 85.2% mAP。\n",
  );
  const [evidence, setEvidence] = useState("[E1] Method A achieved 85.2% mAP on dataset X.\n");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.workflowPresets().then(setPresets).catch(() => undefined);
  }, []);

  const send = useCallback(async () => {
    const text = message.trim();
    if (!text || busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    setChat((prev) => [...prev, { role: "user", content: text }]);
    try {
      const state = await api.workflowIntake(text, intake);
      setIntake(state.intake);
      setIntakeState(state);
      const reply = state.complete
        ? `已收集齐必要决策：${JSON.stringify(state.intake)}。现在可以提交并下载可编辑论文包。`
        : `还缺 ${state.missing_fields.join("、")}：\n${state.questions.join("\n")}`;
      setChat((prev) => [...prev, { role: "assistant", content: reply }]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [busy, intake, message]);

  const deliver = useCallback(async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const parsed = parseSections(sections);
      if (!parsed.length) throw new Error("请先填写至少一节正文内容");
      const evidenceBlocks = evidence.split(/\n+/).map((s) => s.trim()).filter(Boolean);
      const blob = await api.workflowDeliverZip({
        intake,
        sections: parsed,
        evidence_blocks: evidenceBlocks,
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "literag_manuscript.zip";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setChat((prev) => [...prev, {
        role: "assistant",
        content: "已通过守卫校验并打包：Markdown / DOCX / 证据附件 / 逐文件 SHA-256 收据。",
      }]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [busy, evidence, intake, sections]);

  return (
    <div className="mx-auto max-w-[1200px] space-y-6 px-5 py-8 sm:px-7">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-ink-900">科研工作流 · 聊天提交可编辑论文</h1>
        <p className="mt-1 text-[13px] text-ink-500">
          审阅文献 → 进行分析 → 绘制科学数据 → 聊天提交可编辑稿件。全部离线纯规则，证据锚点与主张边界可逐项核查。
        </p>
      </div>

      <Card>
        <SectionTitle title="四阶段提示词" hint="点击任一阶段，把对应提示词填入聊天框" />
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => { setStage(p.id); setMessage(p.prompt); }}
              className={`rounded-xl border p-3 text-left transition ${
                stage === p.id
                  ? "border-brand-400 bg-brand-50/70"
                  : "border-ink-200 bg-white hover:border-brand-200"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-semibold text-ink-900">{p.title}</span>
                <Badge tone="brand">{p.stage}</Badge>
              </div>
              <p className="mt-1.5 line-clamp-3 text-[11px] leading-relaxed text-ink-500">{p.prompt}</p>
            </button>
          ))}
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <SectionTitle
            title="聊天提交"
            hint="例如：标题：《检索增强研读》，场景：report，语言：中文"
            right={<Badge tone={intakeState?.complete ? "green" : "amber"}>{intakeState?.complete ? "决策齐备" : "待补充"}</Badge>}
          />
          <div className="max-h-72 space-y-2 overflow-y-auto rounded-lg border border-ink-200/70 bg-ink-50/40 p-3">
            {chat.map((line, i) => (
              <div key={i} className={`text-[12px] leading-relaxed ${line.role === "user" ? "text-brand-800" : "text-ink-700"}`}>
                <span className="mr-1 font-semibold">{line.role === "user" ? "我：" : "Literag："}</span>
                <span className="whitespace-pre-wrap">{line.content}</span>
              </div>
            ))}
          </div>
          <div className="mt-3 flex gap-2">
            <input
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") send(); }}
              placeholder="输入研究问题或提交决策…"
              className="min-w-0 flex-1 rounded-lg border border-ink-200 px-3 py-2 text-[13px] outline-none focus:border-brand-400"
            />
            <button
              type="button"
              onClick={send}
              disabled={busy || !message.trim()}
              className="rounded-lg bg-brand-600 px-4 py-2 text-[13px] font-medium text-white disabled:opacity-50"
            >
              发送
            </button>
          </div>
        </Card>

        <Card>
          <SectionTitle title="可编辑稿件与证据" hint="先用 [E*] 标注证据锚点；交付前会跑稿件守卫与引用校验" />
          <label className="block text-[12px] font-medium text-ink-700">稿件正文（Markdown，## 分节）</label>
          <textarea
            value={sections}
            onChange={(e) => setSections(e.target.value)}
            rows={8}
            className="mt-1 w-full rounded-lg border border-ink-200 p-2.5 font-mono text-[12px] outline-none focus:border-brand-400"
          />
          <label className="mt-3 block text-[12px] font-medium text-ink-700">证据块（每行一条，[E1] 开头）</label>
          <textarea
            value={evidence}
            onChange={(e) => setEvidence(e.target.value)}
            rows={3}
            className="mt-1 w-full rounded-lg border border-ink-200 p-2.5 font-mono text-[12px] outline-none focus:border-brand-400"
          />
          <button
            type="button"
            onClick={deliver}
            disabled={busy}
            className="mt-3 w-full rounded-lg bg-brand-700 px-4 py-2 text-[13px] font-medium text-white disabled:opacity-50"
          >
            提交并下载可编辑论文包（ZIP）
          </button>
        </Card>
      </div>

      {error && <ErrorBar message={error} />}
    </div>
  );
}
