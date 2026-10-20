"use client";

import type { ReactNode } from "react";
import type { Citation } from "@/lib/types";

/**
 * 轻量 Markdown 渲染器（避免为一个渲染器引入依赖链）。
 * 支持标题、列表、引用、代码块、行内强调，并把 [E1] 引用标记渲染成可点击的溯源标签。
 */
export default function Markdown({
  content,
  citations,
  onCite,
}: {
  content: string;
  citations?: Citation[];
  onCite?: (citation: Citation) => void;
}) {
  const blocks = splitBlocks(content || "");
  return <div className="answer-md">{blocks.map((b, i) => renderBlock(b, i, citations, onCite))}</div>;
}

function renderBlock(
  block: { type: string; lines: string[] },
  key: number,
  citations?: Citation[],
  onCite?: (c: Citation) => void,
): ReactNode {
  const { type, lines } = block;
  if (type === "code") {
    return (
      <pre key={key}>
        <code>{lines.join("\n")}</code>
      </pre>
    );
  }
  if (type === "quote") {
    return (
      <blockquote key={key}>
        {lines.map((l, i) => (
          <p key={i}>{renderInline(l, citations, onCite)}</p>
        ))}
      </blockquote>
    );
  }
  if (type === "h2" || type === "h3") {
    const Tag = type;
    return <Tag key={key}>{renderInline(lines[0], citations, onCite)}</Tag>;
  }
  if (type === "ul") {
    return (
      <ul key={key}>
        {lines.map((l, i) => (
          <li key={i}>{renderInline(l.replace(/^[-*]\s+/, ""), citations, onCite)}</li>
        ))}
      </ul>
    );
  }
  if (type === "ol") {
    return (
      <ol key={key}>
        {lines.map((l, i) => (
          <li key={i}>{renderInline(l.replace(/^\d+[.)]\s+/, ""), citations, onCite)}</li>
        ))}
      </ol>
    );
  }
  return (
    <p key={key}>{renderInline(lines.join(" "), citations, onCite)}</p>
  );
}

const INLINE_RE = /(\*\*[^*]+\*\*|`[^`]+`|\[E\d+\])/g;

function renderInline(
  text: string,
  citations?: Citation[],
  onCite?: (c: Citation) => void,
): ReactNode[] {
  const parts = text.split(INLINE_RE).filter((s) => s !== "");
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    const ref = part.match(/^\[E(\d+)\]$/);
    if (ref) {
      const label = ref[1];
      const citation = citations?.find((c) => c.ref === part);
      return (
        <button
          key={i}
          type="button"
          title={citation ? `${citation.paper_title} · p.${citation.page}` : undefined}
          onClick={() => citation && onCite?.(citation)}
          className="mx-0.5 inline-flex items-center rounded-md bg-brand-50 px-1.5 py-0.5 align-middle text-[11px] font-semibold text-brand-700 hover:bg-brand-100"
        >
          {label}
        </button>
      );
    }
    return <span key={i}>{part}</span>;
  });
}

function splitBlocks(content: string) {
  const lines = content.replace(/\r/g, "").split("\n");
  const blocks: { type: string; lines: string[] }[] = [];
  let cur: { type: string; lines: string[] } | null = null;

  const push = (type: string, line: string) => {
    if (cur && cur.type === type) cur.lines.push(line);
    else {
      cur = { type, lines: [line] };
      blocks.push(cur);
    }
  };

  let inCode = false;
  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith("```")) {
      if (inCode) {
        inCode = false;
        cur = null;
      } else {
        inCode = true;
        cur = { type: "code", lines: [] };
        blocks.push(cur);
      }
      continue;
    }
    if (inCode) {
      cur?.lines.push(line);
      continue;
    }
    if (!trimmed) {
      cur = null;
      continue;
    }
    if (trimmed.startsWith("### ")) push("h3", trimmed.slice(4));
    else if (trimmed.startsWith("## ")) push("h2", trimmed.slice(3));
    else if (trimmed.startsWith("> ")) push("quote", trimmed.slice(2));
    else if (/^[-*]\s+/.test(trimmed)) push("ul", trimmed);
    else if (/^\d+[.)]\s+/.test(trimmed)) push("ol", trimmed);
    else push("p", trimmed);
  }
  return blocks;
}
