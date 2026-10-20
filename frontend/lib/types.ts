/** 与后端 schemas 一一对应的前端类型契约。 */

export type ElementType = "text" | "figure" | "table" | "formula";

/** 论文库元数据过滤条件（对应 GET /papers 的 query 参数）。 */
export interface PaperFilters {
  q?: string;
  year?: string;
  venue?: string;
  author?: string;
}

/** 论文库现有年份/venue 取值，供筛选下拉框。 */
export interface PaperFacets {
  years: string[];
  venues: string[];
}

export type PaperStatus = "pending" | "parsing" | "embedding" | "ready" | "failed";

export interface SectionNode {
  id: string;
  title: string;
  level: number;
  page: number;
  children: SectionNode[];
}

export interface Paper {
  paper_id: string;
  title: string;
  authors: string;
  year: string;
  venue: string;
  page_count: number;
  status: PaperStatus;
  parse_engine: string;
  message: string;
  n_text: number;
  n_figure: number;
  n_table: number;
  n_formula: number;
  n_chunk: number;
  created_at: string;
  updated_at: string;
}

export interface PaperDetail extends Paper {
  abstract: string;
  outline: SectionNode[];
}

export interface Element {
  element_id: string;
  paper_id: string;
  element_type: ElementType;
  section_path: string;
  page: number;
  order: number;
  text: string;
  html: string;
  latex: string;
  image_url: string;
  caption: string;
  bbox: number[];
}

export interface HistoryItem {
  role: "user" | "assistant";
  content: string;
}

export interface Citation {
  ref: string;
  paper_id: string;
  paper_title: string;
  page: number;
  section: string;
  element_type: string;
  figure_no: string;
  element_id: string;
  snippet: string;
  image_url: string;
}

export interface Evidence {
  evidence_id: string;
  citation_ref: string;
  paper_id: string;
  paper_title: string;
  element_type: string;
  page: number;
  section: string;
  figure_no: string;
  text: string;
  html: string;
  latex: string;
  image_url: string;
  score: number;
  vlm_note: string;
}

export interface StageInfo {
  name: string;
  elapsed_ms: number;
  detail: string;
}

/** 检索轨迹：把"系统到底做了什么"摊开给用户看（可解释性）。 */
export interface TraceCandidate {
  evidence_id: string;
  chunk_id: string;
  paper_id: string;
  paper_title: string;
  page: number;
  element_type: string;
  figure_no: string;
  dense_rank: number | null;
  sparse_rank: number | null;
  fused_score: number;
  rerank_score: number;
  selected: boolean;
  preview: string;
}

export interface RetrievalTrace {
  original_query: string;
  rewritten_query: string;
  expanded_query: string;
  expand_terms: string[];
  sub_queries: string[];
  intent: string;
  top_k: number;
  evidence_budget: number;
  evidence_tokens: number;
  candidates: TraceCandidate[];
}

/** 证据冲突：多篇论文结论/指标不一致时的显式提示。 */
export interface ConflictNote {
  conflict_id: string;
  kind: "metric" | "stance";
  topic: string;
  detail: string;
  papers: {
    paper_id: string;
    paper_title: string;
    page: number;
    evidence_id: string;
  }[];
}

export interface ChatResponse {
  session_id: string;
  question: string;
  answer: string;
  rewritten_query: string;
  citations: Citation[];
  evidences: Evidence[];
  stages: StageInfo[];
  trace?: RetrievalTrace;
  conflicts?: ConflictNote[];
  degraded: boolean;
  degraded_reason: string;
  elapsed_ms: number;
}

/** 用户反馈闭环 */
export interface FeedbackOut {
  feedback_id: string;
  rating: string;
  created_at: string;
}

export interface FeedbackStats {
  total: number;
  up: number;
  down: number;
  up_rate: number;
}

export interface FeedbackRecord {
  feedback_id: string;
  session_id: string;
  message_id: string;
  question: string;
  answer: string;
  rating: string;
  comment: string;
  paper_ids: string[];
  created_at: string;
}

export interface Preset {
  id: string;
  label: string;
  hint: string;
  prompt: string;
}


export interface PaperCard {
  paper_id: string;
  title: string;
  authors: string;
  year: string;
  venue: string;
  innovation: string;
  method: string;
  dataset: string;
  metrics: string;
  limitations: string;
  contributions: string[];
}

export interface CompareResponse {
  columns: string[];
  rows: Record<string, string>[];
  cards: PaperCard[];
  summary: string;
  degraded: boolean;
}

export interface DevLogRecord {
  id: string;
  ts: string;
  request_id: string;
  kind: string;
  provider: string;
  model: string;
  paper_id: string;
  prompt: string;
  output: string;
  elapsed_ms: number;
  degraded: boolean;
  tags: string[];
}

export interface Capabilities {
  pdf_parser: string;
  embedder: string;
  reranker: string;
  vector_store: string;
  llm: string;
  vlm: string;
  degraded: string;
  prompt_version: string;
  bm25_docs: number;
  vector_docs: number;
}

export interface UploadResult {
  accepted: { paper_id: string; filename: string; status: PaperStatus; reused?: boolean }[];
  rejected: { filename: string; reason: string }[];
}

export interface Session {
  session_id: string;
  title: string;
  paper_ids: string[];
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface SessionMessage {
  message_id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  evidences: Evidence[];
  created_at: string;
}

export interface SessionDetail extends Session {
  messages: SessionMessage[];
}

export interface ApiFailure {
  error: { code: string; message: string; details: Record<string, unknown>; request_id: string };
}
