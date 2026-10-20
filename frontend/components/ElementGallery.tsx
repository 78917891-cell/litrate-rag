"use client";

import { useState } from "react";
import type { Element } from "@/lib/types";
import { assetUrl } from "@/lib/api";
import { truncate } from "@/lib/format";

export default function ElementGallery({
  elements,
  onJump,
}: {
  elements: Element[];
  onJump: (page: number) => void;
}) {
  const [lightbox, setLightbox] = useState<string | null>(null);

  if (elements.length === 0) {
    return <p className="py-6 text-center text-xs text-ink-500">没有提取到该类元素</p>;
  }

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        {elements.map((el) => (
          <div key={el.element_id} className="card overflow-hidden">
            {el.element_type === "figure" && el.image_url && (
              <button
                onClick={() => setLightbox(el.image_url)}
                className="block w-full bg-ink-50"
                title="点击放大"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={assetUrl(el.image_url)}
                  alt={el.caption || `第 ${el.page} 页插图`}
                  className="h-40 w-full object-contain"
                  loading="lazy"
                />
              </button>
            )}

            {el.element_type === "table" && el.html && (
              <div className="max-h-40 overflow-auto scroll-thin p-2">
                <div className="rag-table" dangerouslySetInnerHTML={{ __html: el.html }} />
              </div>
            )}

            {el.element_type === "formula" && (
              <div className="overflow-x-auto scroll-thin bg-ink-900 px-3 py-2">
                <code className="whitespace-nowrap font-mono text-[12px] text-emerald-300">
                  {el.latex || el.text}
                </code>
              </div>
            )}

            <div className="flex items-start gap-2 p-2.5">
              <div className="min-w-0 flex-1">
                <p className="line-clamp-2 text-xs text-ink-700">
                  {truncate(el.caption || el.text || el.latex, 140)}
                </p>
              </div>
              <button
                onClick={() => onJump(el.page)}
                className="shrink-0 rounded-md bg-ink-100 px-2 py-1 text-[11px] font-medium text-ink-700 hover:bg-ink-200"
              >
                p.{el.page}
              </button>
            </div>
          </div>
        ))}
      </div>

      {lightbox && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-ink-900/70 p-8"
          onClick={() => setLightbox(null)}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={assetUrl(lightbox)}
            alt="插图大图"
            className="max-h-full max-w-full rounded-lg bg-white object-contain shadow-pop"
          />
        </div>
      )}
    </>
  );
}
