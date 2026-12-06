"use client";

import type { ReactNode } from "react";
import type { Citation } from "@/lib/types";
import Formula from "./Formula";

/**
 * 轻量 Markdown 渲染器（避免为一个渲染器引入依赖链）。
 * 支持标题、列表、引用、代码块、行内强调、LaTeX 公式，
 * 并把 [E1] 引用标记渲染成可点击的溯源标签。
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
  if (type === "math") {
    // 块级公式：整段交给 KaTeX（display 模式），失败时组件内部会退化成等宽文本
    return <Formula key={key} latex={lines.join("\n").replace(/\$\$$/, "").trim()} display />;
  }
  if (type === "table") {
    // 表格：第 0 行是表头，第 1 行是 |---| 分隔线（已在 splitBlocks 里判型时跳过渲染）
    const rows = lines.map((l) => splitRow(l));
    const head = rows[0] ?? [];
    const body = rows.slice(1);
    return (
      <div key={key} className="my-2 overflow-x-auto scroll-thin">
        <table>
          <thead>
            <tr>
              {head.map((c, i) => (
                <th key={i}>{renderInline(c, citations, onCite)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {body.map((r, ri) => (
              <tr key={ri}>
                {r.map((c, ci) => (
                  <td key={ci}>{renderInline(c, citations, onCite)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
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
  if (type === "h1" || type === "h2" || type === "h3") {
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

const INLINE_RE = /(\$\$[^$]+\$\$|\$[^$\n]+\$|\\\([^)]*\\\)|\*\*[^*]+\*\*|`[^`]+`|\[E\d+\])/g;

/** 表格单元格分隔：`| a | b |` → ["a","b"]，容忍单元格内的转义竖线 `\|` */
function splitRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  const cells: string[] = [];
  let buf = "";
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (ch === "\\" && trimmed[i + 1] === "|") {
      buf += "|";
      i += 1;
    } else if (ch === "|") {
      cells.push(buf.trim());
      buf = "";
    } else {
      buf += ch;
    }
  }
  cells.push(buf.trim());
  return cells;
}

/** 分隔行：| --- | :---: | ---: | */
function isDividerRow(line: string): boolean {
  const t = line.trim();
  if (!t.includes("-")) return false;
  return /^\|?(\s*:?-{2,}:?\s*\|)*\s*:?-{2,}:?\s*\|?$/.test(t);
}

function renderInline(
  text: string,
  citations?: Citation[],
  onCite?: (c: Citation) => void,
): ReactNode[] {
  const parts = text.split(INLINE_RE).filter((s) => s !== "");
  return parts.map((part, i) => {
    // 行内公式：$$...$$ 优先级高于 $...$，否则 $$x$$ 会被拆成两段 $
    if (part.startsWith("$$") && part.endsWith("$$") && part.length > 4) {
      return <Formula key={i} latex={part.slice(2, -2)} />;
    }
    if (part.startsWith("$") && part.endsWith("$") && part.length > 2) {
      return <Formula key={i} latex={part.slice(1, -1)} />;
    }
    if (part.startsWith("\\(") && part.endsWith("\\)")) {
      return <Formula key={i} latex={part.slice(2, -2)} />;
    }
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
  let inMath = false;
  for (let li = 0; li < lines.length; li += 1) {
    const line = lines[li];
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

    // 块级公式：$$ ... $$ 单独成段（可跨行）。必须优先于其他规则，
    // 否则公式里的 `-` `*` `#` 会被误判成列表或标题。
    if (trimmed.startsWith("$$")) {
      if (inMath) {
        cur?.lines.push(line);
        inMath = false;
        cur = null;
      } else if (trimmed.length > 4 && trimmed.endsWith("$$")) {
        // 单行 $$...$$
        push("math", trimmed.slice(2, -2));
        cur = null;
      } else {
        inMath = true;
        cur = { type: "math", lines: [trimmed.slice(2)] };
        blocks.push(cur);
      }
      continue;
    }
    if (inMath) {
      cur?.lines.push(line);
      continue;
    }

    if (!trimmed) {
      cur = null;
      continue;
    }
    // 表格：当前行是 `| ... |` 且下一行是分隔线时，才开始建表。
    // 只判「含竖线」不够——正文里的 `a | b` 也会误判，必须要求紧跟分隔线。
    if (trimmed.startsWith("|") && isDividerRow(lines[li + 1] ?? "")) {
      if (cur && cur.type === "table") cur.lines.push(trimmed);
      else {
        cur = { type: "table", lines: [trimmed] };
        blocks.push(cur);
      }
      continue;
    }
    if (isDividerRow(trimmed) && cur && cur.type === "table") {
      // 分隔线只作表头标记，不渲染
      continue;
    }
    if (trimmed.startsWith("|") && cur && cur.type === "table") {
      cur.lines.push(trimmed);
      continue;
    }
    if (trimmed.startsWith("### ")) push("h3", trimmed.slice(4));
    else if (trimmed.startsWith("## ")) push("h2", trimmed.slice(3));
    else if (trimmed.startsWith("# ")) push("h1", trimmed.slice(2));
    else if (trimmed.startsWith("> ")) push("quote", trimmed.slice(2));
    else if (/^[-*]\s+/.test(trimmed)) push("ul", trimmed);
    else if (/^\d+[.)]\s+/.test(trimmed)) push("ol", trimmed);
    else push("p", trimmed);
  }
  return blocks;
}
