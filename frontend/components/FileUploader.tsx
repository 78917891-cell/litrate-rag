"use client";

import { useRef, useState } from "react";

export default function FileUploader({
  onUpload,
  busy,
}: {
  onUpload: (files: File[]) => void;
  busy: boolean;
}) {
  const [hover, setHover] = useState(false);
  const [names, setNames] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const pick = (list: FileList | null) => {
    if (!list || list.length === 0) return;
    const pdfs = Array.from(list).filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    setNames(pdfs.map((f) => f.name));
    if (pdfs.length) onUpload(pdfs);
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setHover(true);
      }}
      onDragLeave={() => setHover(false)}
      onDrop={(e) => {
        e.preventDefault();
        setHover(false);
        pick(e.dataTransfer.files);
      }}
      onClick={() => inputRef.current?.click()}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          inputRef.current?.click();
        }
      }}
      role="button"
      tabIndex={0}
      aria-label="选择或拖入 PDF 论文上传"
      className={`cursor-pointer rounded-2xl border-2 border-dashed px-6 py-7 text-center transition duration-200 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-brand-200 ${
        hover
          ? "border-brand-400 bg-brand-50 shadow-pop"
          : "border-brand-200/80 bg-gradient-to-b from-brand-50/70 to-white hover:border-brand-300 hover:bg-brand-50/50"
      }`}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".pdf"
        multiple
        hidden
        onChange={(e) => pick(e.target.files)}
      />
      <div className="mx-auto mb-3 grid h-12 w-12 place-items-center rounded-2xl bg-gradient-to-br from-brand-500 to-brand-700 text-white shadow-float">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
          <path d="M12 16V4m0 0L8 8m4-4 4 4" />
          <path d="M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
        </svg>
      </div>
      <p className="text-sm font-semibold text-ink-800">
        {busy ? "正在上传并入库…" : "拖入 PDF 论文，或点击选择"}
      </p>
      <p className="mt-1 text-xs text-ink-500">
        支持批量上传 · 自动完成 版面解析 → 图表理解 → 分块 → 向量入库
      </p>
      {names.length > 0 && !busy && (
        <p className="mt-2 truncate text-xs text-ink-500">最近选择：{names.join("、")}</p>
      )}

      <div className="mt-4 rounded-xl border border-brand-100 bg-white/80 px-3.5 py-2.5 text-left">
        <p className="text-[11px] font-semibold text-brand-800">使用与版权提示</p>
        <ul className="mt-1 space-y-0.5 text-[11px] leading-relaxed text-ink-500">
          <li>· 请仅上传你有权使用的文献（自购、机构授权或开放获取版本）。</li>
          <li>· 系统仅在本机解析与建索引，不会对外分发原文；引用信息仅供个人研读与综述写作参考。</li>
          <li>· 涉及第三方图表、公式与数据集时，请遵循原文许可协议并规范标注出处。</li>
        </ul>
      </div>
    </div>
  );
}
