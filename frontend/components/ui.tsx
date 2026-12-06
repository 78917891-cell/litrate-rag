"use client";

import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";

export function Card({
  children,
  className = "",
  padded = true,
}: {
  children: ReactNode;
  className?: string;
  padded?: boolean;
}) {
  return (
    <div className={`card ${padded ? "p-5" : ""} ${className}`}>{children}</div>
  );
}

export function SectionTitle({
  title,
  hint,
  right,
}: {
  title: string;
  hint?: string;
  right?: ReactNode;
}) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <div className="flex min-w-0 items-start gap-2.5">
        <span className="mt-0.5 h-4 w-1 shrink-0 rounded-full bg-gradient-to-b from-brand-400 to-brand-700" />
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold tracking-tight text-ink-900">{title}</h2>
          {hint && <p className="mt-0.5 text-xs leading-relaxed text-ink-500">{hint}</p>}
        </div>
      </div>
      {right}
    </div>
  );
}

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "brand" | "green" | "amber" | "rose" | "slate";
}) {
  const tones: Record<string, string> = {
    neutral: "bg-ink-100 text-ink-600",
    brand: "bg-brand-50 text-brand-700 ring-1 ring-inset ring-brand-100",
    green: "bg-emerald-50 text-emerald-700",
    amber: "bg-amber-50 text-amber-700",
    rose: "bg-rose-50 text-rose-700",
    slate: "bg-slate-100 text-slate-600",
  };
  return <span className={`chip ${tones[tone]}`}>{children}</span>;
}

export function Button({
  className = "btn-ghost",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { className?: string }) {
  return <button className={className} {...props} />;
}

export function Input({
  className = "",
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { className?: string }) {
  return <input className={`input ${className}`} {...props} />;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-xs text-ink-500">
      <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
      {label}
    </span>
  );
}

export function Empty({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-ink-200 bg-gradient-to-b from-white to-ink-50/60 px-6 py-12 text-center">
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand-50 text-brand-500 ring-1 ring-inset ring-brand-100">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
          <path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z" />
          <path d="M14 3v5h5M9 13h6M9 17h4" />
        </svg>
      </span>
      <p className="text-sm font-semibold text-ink-700">{title}</p>
      {hint && <p className="max-w-sm text-xs leading-relaxed text-ink-500">{hint}</p>}
    </div>
  );
}

export function ErrorBar({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="mb-3 flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5">
      <p className="flex items-center gap-2 text-xs text-rose-700">
        <span className="grid h-4 w-4 shrink-0 place-items-center rounded-full bg-rose-500 text-[10px] font-bold text-white">!</span>
        {message}
      </p>
      {onRetry && (
        <button onClick={onRetry} className="shrink-0 text-xs font-semibold text-rose-700 underline underline-offset-2">
          重试
        </button>
      )}
    </div>
  );
}

/** 加载骨架：接口返回前占位，避免列表从空白突然跳出来 */
export function Skeleton({ className = "" }: { className?: string }) {
  return (
    <div
      className={`animate-pulse rounded-lg bg-gradient-to-r from-ink-100 via-white to-ink-100 bg-[length:200%_100%] ${className}`}
    />
  );
}

export function PaperCardSkeleton() {
  return (
    <div className="card p-4" aria-hidden="true">
      <div className="flex gap-2.5">
        <Skeleton className="h-8 w-8 shrink-0 rounded-xl" />
        <div className="min-w-0 flex-1 space-y-2">
          <Skeleton className="h-3.5 w-4/5" />
          <Skeleton className="h-2.5 w-1/2" />
        </div>
      </div>
      <div className="mt-4 flex flex-wrap gap-1.5">
        {[1, 2, 3, 4, 5].map((i) => (
          <Skeleton key={i} className="h-4 w-12 rounded-md" />
        ))}
      </div>
      <div className="mt-4 flex gap-2 border-t border-ink-100 pt-3">
        <Skeleton className="h-7 w-14 rounded-lg" />
        <Skeleton className="h-7 w-14 rounded-lg" />
        <Skeleton className="h-7 w-16 rounded-lg" />
      </div>
    </div>
  );
}
