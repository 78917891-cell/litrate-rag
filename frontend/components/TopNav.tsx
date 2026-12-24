"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Capabilities } from "@/lib/types";

const LINKS = [
  { href: "/", label: "论文库" },
  { href: "/chat", label: "精读对话" },
  { href: "/workflow", label: "科研工作流" },
  { href: "/compare", label: "横向对比" },
  { href: "/projects", label: "研读项目" },
  { href: "/feedback", label: "Bad Case" },
  { href: "/eval", label: "评测报告" },
  { href: "/prompts", label: "Prompt 版本" },
  { href: "/devlog", label: "开发日志" },
];

export default function TopNav() {
  const pathname = usePathname();
  const [caps, setCaps] = useState<Capabilities | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .capabilities()
      .then((c) => alive && setCaps(c))
      .catch(() => undefined);
    const timer = setInterval(() => {
      // 标签页不可见时停止轮询，避免后台空转发请求
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      api
        .capabilities()
        .then((c) => alive && setCaps(c))
        .catch(() => undefined);
    }, 20000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <header className="sticky top-0 z-30 border-b border-ink-200/70 bg-white/80 backdrop-blur-xl print:hidden">
      <div className="mx-auto flex w-full max-w-[1400px] items-center gap-4 px-5 py-2.5 sm:px-7">
        <Link href="/" className="group flex shrink-0 items-center gap-2.5">
          <span className="relative grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-brand-400 via-brand-600 to-brand-800 text-[15px] font-bold text-white shadow-float transition group-hover:scale-105">
            L
            <span className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-emerald-400" />
          </span>
          <span className="leading-tight">
            <span className="block text-[15px] font-semibold tracking-tight text-ink-900">Literag</span>
            <span className="hidden text-[10px] tracking-wide text-ink-400 sm:block">多模态论文研读助手</span>
          </span>
        </Link>

        <div className="hidden h-6 w-px shrink-0 bg-ink-200 sm:block" />

        <nav className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {LINKS.map((l) => {
            const active = pathname === l.href || (l.href !== "/" && pathname.startsWith(l.href));
            return (
              <Link
                key={l.href}
                href={l.href}
                className={`shrink-0 rounded-lg px-3 py-1.5 text-[13px] transition duration-200 ${
                  active
                    ? "bg-brand-50 font-semibold text-brand-700 ring-1 ring-inset ring-brand-100"
                    : "font-medium text-ink-500 hover:bg-white hover:text-ink-800"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto hidden shrink-0 items-center gap-1.5 text-[11px] lg:flex">
          {caps ? (
            <>
              <span className="chip border border-ink-200/70 bg-white text-ink-500">解析 {caps.pdf_parser}</span>
              <span className="chip border border-ink-200/70 bg-white text-ink-500">向量 {caps.embedder}</span>
              <span className="chip border border-ink-200/70 bg-white text-ink-500">重排 {caps.reranker}</span>
              <span
                className={`chip border ${
                  caps.degraded === "True"
                    ? "border-amber-200 bg-amber-50 text-amber-700"
                    : "border-emerald-200 bg-emerald-50 text-emerald-700"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    caps.degraded === "True" ? "bg-amber-500" : "bg-emerald-500"
                  }`}
                />
                {caps.degraded === "True" ? "降级模式" : "全链路就绪"}
              </span>
            </>
          ) : (
            <span className="chip border border-ink-200/70 bg-white text-ink-400">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-ink-300" />
              连接后端…
            </span>
          )}
        </div>
      </div>
    </header>
  );
}
