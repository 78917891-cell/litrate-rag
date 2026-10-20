export function shortId(id: string, n = 10): string {
  return id.length > n ? `${id.slice(0, n)}…` : id;
}

export function formatTime(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (v: number) => String(v).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function truncate(text: string, n: number): string {
  if (!text) return "";
  return text.length > n ? `${text.slice(0, n)}…` : text;
}

export function statusLabel(status: string): string {
  return (
    {
      pending: "排队中",
      parsing: "解析版面",
      embedding: "向量入库",
      ready: "已就绪",
      failed: "失败",
    }[status] ?? status
  );
}

export function kindLabel(kind: string): string {
  return (
    {
      ingest: "论文入库",
      ingest_error: "入库失败",
      embed: "向量化",
      rewrite: "查询改写",
      vlm: "VLM 读图",
      generate: "生成回答",
      compare: "论文对比",
    }[kind] ?? kind
  );
}

export function elementLabel(type: string): string {
  return { text: "正文", figure: "插图", table: "表格", formula: "公式" }[type] ?? type;
}
