import type { Metadata } from "next";
import "./globals.css";
import TopNav from "@/components/TopNav";

export const metadata: Metadata = {
  title: "Literag · 学术文献多模态 RAG 研读助手",
  description: "版面解析 + VLM 视觉理解 + 混合检索 + 引用溯源，辅助研究生精读顶会论文",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="flex min-h-screen flex-col">
        <TopNav />
        <main className="mx-auto w-full max-w-[1400px] flex-1 px-5 pb-16 pt-5">{children}</main>
        <footer className="border-t border-ink-200 bg-white/60 px-5 py-4 text-center text-xs text-ink-500">
          <p>
            Literag · 学术文献多模态 RAG 研读助手 —— 仅用于个人科研研读与学习，不上传/不二次分发论文原文。
          </p>
          <p className="mt-1">
            上传论文版权归原作者与出版方所有，请遵守所在机构与出版方许可使用；生成内容仅供参考，引用请以 PDF 原文为准。
          </p>
        </footer>
      </body>
    </html>
  );
}
