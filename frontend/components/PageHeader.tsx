"use client";

import { usePathname } from "next/navigation";

const META: { match: string; kicker: string; title: string; desc: string }[] = [
  {
    match: "/chat",
    kicker: "AI 精读工作台",
    title: "精读对话",
    desc: "选定论文后提问，回答带 [E*] 引用，右侧可逐条核对检索轨迹与证据块",
  },
  {
    match: "/compare",
    kicker: "跨文献分析",
    title: "横向对比",
    desc: "按统一维度自动生成对比表，标注来源与指标差值，可一键导出 CSV",
  },
  {
    match: "/projects",
    kicker: "研读沉淀",
    title: "研读项目",
    desc: "以科研任务为单位组织论文、会话与批注，刷新后接着上次进度继续",
  },
  {
    match: "/feedback",
    kicker: "质量复盘",
    title: "Bad Case 复盘",
    desc: "点踩必须标注错误类型，按类型聚合分布，直接反哺 Prompt 与检索策略",
  },
  {
    match: "/eval",
    kicker: "评测验证",
    title: "评测报告",
    desc: "20 题评测集与 Naive RAG 基线对比：Recall@6 / nDCG / 引用准确率",
  },
  {
    match: "/prompts",
    kicker: "提示词演进",
    title: "Prompt 版本",
    desc: "每个版本都记录上一版暴露的问题与本版改动，版本号与代码常量一致",
  },
  {
    match: "/devlog",
    kicker: "全链路留痕",
    title: "开发日志",
    desc: "每次模型调用的 Prompt、输出、模型与耗时统一落盘，可查可导出",
  },
];

export default function PageHeader() {
  const pathname = usePathname() || "/";
  // 首页有自己的主视觉；论文详情页自带论文标题，都不再叠一层页头
  if (pathname === "/" || pathname.startsWith("/papers/")) return null;
  const meta = META.find((m) => pathname.startsWith(m.match));
  if (!meta) return null;

  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="animate-fadeUp">
        <span className="section-kicker">{meta.kicker}</span>
        <h1 className="mt-2 text-[22px] font-semibold tracking-tight text-ink-900 sm:text-[24px]">{meta.title}</h1>
        <p className="mt-1 text-xs leading-relaxed text-ink-500">{meta.desc}</p>
      </div>
      <div className="hidden items-center gap-1.5 text-[11px] text-ink-400 lg:flex">
        <span className="chip border border-ink-200/70 bg-white">引用溯源</span>
        <span className="chip border border-ink-200/70 bg-white">检索轨迹</span>
        <span className="chip border border-ink-200/70 bg-white">证据可核对</span>
      </div>
    </div>
  );
}
