"use client";

import type { SectionNode } from "@/lib/types";

export default function OutlineTree({
  nodes,
  activeId,
  onJump,
}: {
  nodes: SectionNode[];
  activeId?: string;
  onJump: (page: number, id: string) => void;
}) {
  if (nodes.length === 0) {
    return <p className="px-1 py-3 text-xs text-ink-500">未能识别章节结构（PDF 可能缺失标题字号信息）</p>;
  }
  return (
    <ul className="space-y-0.5">
      {nodes.map((n) => (
        <li key={n.id}>
          <button
            onClick={() => onJump(n.page, n.id)}
            className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs transition ${
              activeId === n.id ? "bg-brand-50 text-brand-700" : "text-ink-700 hover:bg-ink-50"
            }`}
            style={{ paddingLeft: `${(n.level - 1) * 12 + 8}px` }}
          >
            <span className="truncate">{n.title}</span>
            <span className="ml-auto shrink-0 text-[11px] text-ink-400">p.{n.page}</span>
          </button>
          {n.children.length > 0 && (
            <OutlineTree nodes={n.children} activeId={activeId} onJump={onJump} />
          )}
        </li>
      ))}
    </ul>
  );
}
