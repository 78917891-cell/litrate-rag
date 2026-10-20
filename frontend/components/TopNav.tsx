"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Capabilities } from "@/lib/types";

const LINKS = [
  { href: "/", label: "论文库" },
  { href: "/chat", label: "精读对话" },
  { href: "/compare", label: "横向对比" },
  { href: "/projects", label: "研读项目" },
  { href: "/feedback", label: "Bad Case" },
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
    <header className="sticky top-0 z-30 border-b border-ink-200 bg-white/85 backdrop-blur print:hidden">
      <div className="mx-auto flex w-full max-w-[1400px] items-center gap-6 px-5 py-3">
        <Link href="/" className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-lg bg-brand-600 text-[13px] font-bold text-white">
            L
          </span>
          <span className="text-[15px] font-semibold tracking-tight text-ink-900">Literag</span>
          <span className="hidden text-xs text-ink-500 sm:inline">多模态论文研读助手</span>
        </Link>

        <nav className="flex items-center gap-1">
          {LINKS.map((l) => {
            const active = pathname === l.href || (l.href !== "/" && pathname.startsWith(l.href));
            return (
              <Link
                key={l.href}
                href={l.href}
                className={`rounded-lg px-3 py-1.5 text-sm transition ${
                  active ? "bg-brand-50 font-medium text-brand-700" : "text-ink-600 hover:bg-ink-100"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto hidden items-center gap-2 text-[11px] text-ink-500 lg:flex">
          {caps ? (
            <>
              <span className="chip bg-ink-100 text-ink-600">解析 {caps.pdf_parser}</span>
              <span className="chip bg-ink-100 text-ink-600">向量 {caps.embedder}</span>
              <span className="chip bg-ink-100 text-ink-600">重排 {caps.reranker}</span>
              <span
                className={`chip ${
                  caps.degraded === "True" ? "bg-amber-50 text-amber-700" : "bg-emerald-50 text-emerald-700"
                }`}
              >
                {caps.degraded === "True" ? "降级模式" : "全链路就绪"}
              </span>
            </>
          ) : (
            <span className="chip bg-ink-100 text-ink-500">连接后端…</span>
          )}
        </div>
      </div>
    </header>
  );
}
