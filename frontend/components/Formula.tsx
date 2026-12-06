"use client";

import katex from "katex";
import { useMemo } from "react";

/**
 * LaTeX 公式渲染。
 *
 * 为什么需要：论文研读场景里的公式是核心内容，原来的轻量 Markdown 渲染器会把
 * `L = \Sigma_i \lambda_i ||f(x)-\phi(x)||^2` 当成纯文本吐出来，符号释义也就白给了。
 *
 * 安全约束：KaTeX 的 trust 必须关掉（默认即关闭）。公式文本来自论文原文与模型输出，
 * 属于不可信输入；开启 trust 会允许 \href / \htmlClass 注入任意链接与样式，
 * 等于给 XSS 开后门。这里显式传 trust:false 并关闭 throwOnError——渲染失败就
 * 退化成等宽文本，绝不因为一个坏公式把整段回答渲染成空白。
 */
export default function Formula({
  latex,
  display = false,
  className = "",
}: {
  latex: string;
  display?: boolean;
  className?: string;
}) {
  const html = useMemo(() => {
    try {
      return katex.renderToString(latex, {
        displayMode: display,
        throwOnError: false,
        trust: false,
        strict: "ignore",
        output: "html",
        macros: {
          "\\R": "\\mathbb{R}",
          "\\E": "\\mathbb{E}",
        },
      });
    } catch {
      return "";
    }
  }, [latex, display]);

  if (!html) {
    return (
      <code className={`rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.9em] ${className}`}>
        {latex}
      </code>
    );
  }

  return (
    <span
      className={`${display ? "my-2 block overflow-x-auto text-center" : "inline-block align-middle"} ${className}`}
      // KaTeX 输出的是受控 HTML（trust:false 已禁用链接与自定义样式注入）
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
