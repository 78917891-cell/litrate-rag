"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, Card, ErrorBar, SectionTitle } from "@/components/ui";
import { api, type FormulaFigureResult, type InnovationScanResult, type WorkflowIntakeState, type WorkflowPreset } from "@/lib/api";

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
  const [ffMechanism, setFfMechanism] = useState("");
  const [ffFormula, setFfFormula] = useState("f = r + a * (d - r)");
  const [ffValues, setFfValues] = useState('{"r": 0.3, "d": 0.9, "a": 0.65}');
  const [ffSpec, setFfSpec] = useState("");
  const [ffTitle, setFfTitle] = useState("残差门控：门控只缩放修正量");
  const [ffResult, setFfResult] = useState<FormulaFigureResult | null>(null);
  const [scanText, setScanText] = useState(
    "与常规单遍重建不同，本文提出误差反馈与双目标对抗训练，提升异常检测 F1 [E2]。\n第二遍把第一遍的重建偏差作为反馈矩阵，改变注意力的关注位置 [E1]。",
  );
  const [scanFormulas, setScanFormulas] = useState("f = r + a * (d - r)");
  const [scanAblations, setScanAblations] = useState(
    '[{"component":"误差反馈","metric":"F1","baseline":0.812,"variant":0.874,"higher_is_better":true,"source":"Table 2"}]',
  );
  const [scanResult, setScanResult] = useState<InnovationScanResult | null>(null);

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

  const makeFormulaFigure = useCallback(async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const values = ffValues.trim() ? JSON.parse(ffValues) : {};
      const spec = ffSpec.trim() ? JSON.parse(ffSpec) : {};
      const res = await api.workflowFormulaFigure({
        formula: ffFormula,
        mechanism: ffMechanism || null,
        values,
        spec,
        title: ffTitle,
      });
      setFfResult(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [busy, ffFormula, ffMechanism, ffSpec, ffTitle, ffValues]);

  const runInnovationScan = useCallback(async () => {
    if (busy || !scanText.trim()) return;
    setBusy(true);
    setError("");
    try {
      const formulas = scanFormulas.split(/\n+/).map((s) => s.trim()).filter(Boolean);
      const ablations = scanAblations.trim() ? JSON.parse(scanAblations) : [];
      const res = await api.workflowInnovationScan({
        method_text: scanText,
        formulas,
        ablations,
      });
      setScanResult(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [busy, scanAblations, scanFormulas, scanText]);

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

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <SectionTitle
            title="公式做图（机制示意）"
            hint="公式或显式机制 + 示例值 → 确定性计算并生成可逐个编辑的 SVG；示意值不代表实测"
            right={<Badge tone="brand">{ffResult ? ffResult.mechanism : "formula-figure"}</Badge>}
          />
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="text-[12px] font-medium text-ink-700">
              机制
              <select
                value={ffMechanism}
                onChange={(e) => setFfMechanism(e.target.value)}
                className="mt-1 w-full rounded-lg border border-ink-200 bg-white px-2 py-1.5 text-[12px] outline-none focus:border-brand-400"
              >
                <option value="">按公式自动识别</option>
                <option value="residual_gate">残差门控 residual_gate</option>
                <option value="weighted_update">加权更新 weighted_update</option>
                <option value="triplet_margin">三元组间隔 triplet_margin</option>
                <option value="masked_attention">掩码注意力 masked_attention</option>
                <option value="topk_routing">Top-k 路由 topk_routing</option>
                <option value="distance_selection">距离选择 distance_selection</option>
                <option value="local_filter">局部相关 local_filter</option>
                <option value="generic_expression">通用表达式 generic_expression</option>
              </select>
            </label>
            <label className="text-[12px] font-medium text-ink-700">
              图题
              <input
                value={ffTitle}
                onChange={(e) => setFfTitle(e.target.value)}
                className="mt-1 w-full rounded-lg border border-ink-200 px-2 py-1.5 text-[12px] outline-none focus:border-brand-400"
              />
            </label>
          </div>
          <label className="mt-2 block text-[12px] font-medium text-ink-700">
            公式
            <input
              value={ffFormula}
              onChange={(e) => setFfFormula(e.target.value)}
              className="mt-1 w-full rounded-lg border border-ink-200 px-2.5 py-1.5 font-mono text-[12px] outline-none focus:border-brand-400"
            />
          </label>
          <label className="mt-2 block text-[12px] font-medium text-ink-700">
            标量 / 向量示例值（JSON）
            <textarea
              value={ffValues}
              onChange={(e) => setFfValues(e.target.value)}
              rows={2}
              className="mt-1 w-full rounded-lg border border-ink-200 p-2 font-mono text-[11px] outline-none focus:border-brand-400"
            />
          </label>
          <label className="mt-2 block text-[12px] font-medium text-ink-700">
            结构规格 spec（可选；注意力 / 路由 / 滤波等机制用 JSON）
            <textarea
              value={ffSpec}
              onChange={(e) => setFfSpec(e.target.value)}
              rows={2}
              placeholder='例如 {"scores":[0.6,1.7,-0.3,2.2,1.2],"row":2,"values":[[0.15,0.8,0.6],...]}'
              className="mt-1 w-full rounded-lg border border-ink-200 p-2 font-mono text-[11px] outline-none focus:border-brand-400"
            />
          </label>
          <button
            type="button"
            onClick={makeFormulaFigure}
            disabled={busy}
            className="mt-3 w-full rounded-lg bg-brand-700 px-4 py-2 text-[13px] font-medium text-white disabled:opacity-50"
          >
            生成公式机制图（SVG）
          </button>
          {ffResult && (
            <div className="mt-3">
              <div
                className="overflow-hidden rounded-lg border border-ink-200 bg-white [&_svg]:h-auto [&_svg]:w-full"
                dangerouslySetInnerHTML={{ __html: ffResult.svg }}
              />
              <p className="mt-2 whitespace-pre-wrap text-[11px] leading-relaxed text-ink-500">{ffResult.caption}</p>
              <p className="mt-1 font-mono text-[10px] text-ink-400">sha256 {ffResult.sha256.slice(0, 16)} · {ffResult.n_objects} 图元</p>
            </div>
          )}
        </Card>

        <Card>
          <SectionTitle
            title="寻找创新点（线索扫描）"
            hint="规则扫描对比/提出表述、公式机制与消融差值；只给候选与复核项，不判断新颖性"
            right={<Badge tone={scanResult?.ok ? "green" : "amber"}>{scanResult ? `${scanResult.stats.candidates} 条候选` : "innovation-scan"}</Badge>}
          />
          <label className="block text-[12px] font-medium text-ink-700">
            方法描述（可带 [E*] 证据锚点）
            <textarea
              value={scanText}
              onChange={(e) => setScanText(e.target.value)}
              rows={5}
              className="mt-1 w-full rounded-lg border border-ink-200 p-2.5 text-[12px] outline-none focus:border-brand-400"
            />
          </label>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            <label className="text-[12px] font-medium text-ink-700">
              公式（每行一条）
              <textarea
                value={scanFormulas}
                onChange={(e) => setScanFormulas(e.target.value)}
                rows={2}
                className="mt-1 w-full rounded-lg border border-ink-200 p-2 font-mono text-[11px] outline-none focus:border-brand-400"
              />
            </label>
            <label className="text-[12px] font-medium text-ink-700">
              消融 JSON（可选）
              <textarea
                value={scanAblations}
                onChange={(e) => setScanAblations(e.target.value)}
                rows={2}
                className="mt-1 w-full rounded-lg border border-ink-200 p-2 font-mono text-[11px] outline-none focus:border-brand-400"
              />
            </label>
          </div>
          <button
            type="button"
            onClick={runInnovationScan}
            disabled={busy || !scanText.trim()}
            className="mt-3 w-full rounded-lg bg-brand-700 px-4 py-2 text-[13px] font-medium text-white disabled:opacity-50"
          >
            扫描创新点线索
          </button>
          {scanResult && (
            <div className="mt-3 space-y-2">
              {scanResult.decisive && (
                <div className="rounded-lg border border-brand-200 bg-brand-50/60 p-3 text-[12px] leading-relaxed text-ink-700">
                  <div className="font-semibold text-ink-900">一句话主线 · {scanResult.decisive.mechanism}</div>
                  <p className="mt-1">{scanResult.decisive.main_message}</p>
                  <p className="mt-1 text-ink-500">建议画法：{scanResult.decisive.operation.encoding}</p>
                </div>
              )}
              <div className="space-y-1.5">
                {scanResult.candidates.map((c) => (
                  <div key={c.id} className="rounded-lg border border-ink-200/70 bg-white p-2 text-[12px]">
                    <div className="flex items-center gap-2">
                      <Badge tone={c.level === "primary" ? "green" : c.level === "support" ? "brand" : "amber"}>{c.level}</Badge>
                      <span className="font-mono text-[11px] text-ink-400">{c.id} · {c.score}</span>
                    </div>
                    <p className="mt-1 text-ink-800">{c.sentence}</p>
                    <p className="mt-1 text-[11px] text-ink-400">{c.source}{c.mechanisms?.length ? ` · ${c.mechanisms.join(" / ")}` : ""}</p>
                  </div>
                ))}
              </div>
              {scanResult.method_graph.nodes.length > 0 && (
                <div className="rounded-lg border border-ink-200/70 p-2 text-[11px] leading-relaxed text-ink-600">
                  <div className="font-semibold text-ink-800">方法图草稿（规则推断，需原文核实）</div>
                  {scanResult.method_graph.nodes.map((n) => (
                    <div key={n.id} className="mt-1">
                      <span className="font-mono">{n.id}</span>（{n.emphasis}）：{n.label}
                    </div>
                  ))}
                  {scanResult.method_graph.edges.map((e) => (
                    <div key={e.id} className="text-ink-400">{e.from} → {e.to}（{e.kind}）</div>
                  ))}
                </div>
              )}
              {scanResult.cautions.length > 0 && (
                <ul className="list-disc space-y-1 pl-5 text-[11px] text-amber-700">
                  {scanResult.cautions.map((c, i) => <li key={i}>{c}</li>)}
                </ul>
              )}
            </div>
          )}
        </Card>
      </div>

      {error && <ErrorBar message={error} />}
    </div>
  );
}
