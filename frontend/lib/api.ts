import type {
  Capabilities,
  ChatResponse,
  CompareResponse,
  DevLogRecord,
  DocContent,
  DocMeta,
  Element,
  FeedbackOut,
  FeedbackRecord,
  FeedbackStats,
  Paper,
  PaperDetail,
  PaperFacets,
  PaperFilters,
  Preset,
  Project,
  ProjectAnnotation,
  ProjectDetail,
  PromptVersionList,
  Session,
  SessionDetail,
  UploadResult,
} from "./types";

const RAW_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1").replace(/\/+$/, "");
export const API_BASE = RAW_BASE;
/** image_url 形如 /api/v1/papers/xx/assets/yy.png，需要拼上后端源地址 */
export const API_ORIGIN = RAW_BASE.replace(/\/api\/v\d+$/, "");

export function assetUrl(imageUrl: string): string {
  if (!imageUrl) return "";
  if (imageUrl.startsWith("http")) return imageUrl;
  return `${API_ORIGIN}${imageUrl.startsWith("/") ? "" : "/"}${imageUrl}`;
}

export function paperUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export class ApiError extends Error {
  code: string;
  status: number;
  requestId: string;

  constructor(message: string, code: string, status: number, requestId: string) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
  }
}

const MESSAGES: Record<string, string> = {
  upstream_error: "模型服务调用失败，请稍后重试",
  provider_unavailable: "模型服务未就绪（可能未配置 API Key）",
  validation_failed: "请求参数有误",
  bad_request: "请求无效",
  not_found: "资源不存在",
  conflict: "资源状态冲突",
  payload_too_large: "文件过大",
  rate_limited: "请求过于频繁",
  internal_error: "服务内部错误",
  network_error: "无法连接后端服务，请确认 FastAPI 已启动",
};

async function parseError(res: Response): Promise<never> {
  let code = "internal_error";
  let message = "";
  let requestId = "";
  let details: Record<string, unknown> = {};
  try {
    const body = await res.json();
    const e = body?.error ?? {};
    code = e.code ?? code;
    message = e.message ?? "";
    requestId = e.request_id ?? "";
    details = e.details ?? {};
  } catch {
    /* 非 JSON 响应 */
  }
  const friendly = MESSAGES[code] ?? "请求失败";
  const suffix = message ? `（${message}）` : "";
  throw new ApiError(`${friendly}${suffix}`, code, res.status, requestId);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new ApiError(MESSAGES.network_error, "network_error", 0, "");
  }
  if (!res.ok) return parseError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

async function requestText(path: string): Promise<string> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`);
  } catch {
    throw new ApiError(MESSAGES.network_error, "network_error", 0, "");
  }
  if (!res.ok) return parseError(res);
  return res.text();
}

async function requestBlob(path: string, init?: RequestInit): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new ApiError(MESSAGES.network_error, "network_error", 0, "");
  }
  if (!res.ok) return parseError(res);
  return res.blob();
}

export const api = {
  capabilities: () => request<Capabilities>("/system/capabilities"),
  listPapers: (filters: PaperFilters = {}) => {
    const params = new URLSearchParams();
    if (filters.q?.trim()) params.set("q", filters.q.trim());
    if (filters.year?.trim()) params.set("year", filters.year.trim());
    if (filters.venue?.trim()) params.set("venue", filters.venue.trim());
    if (filters.author?.trim()) params.set("author", filters.author.trim());
    const qs = params.toString();
    return request<Paper[]>(`/papers${qs ? `?${qs}` : ""}`);
  },
  paperFacets: () => request<PaperFacets>("/papers/facets"),
  getPaper: (id: string) => request<PaperDetail>(`/papers/${id}`),
  getElements: (id: string, type?: string) =>
    request<Element[]>(`/papers/${id}/elements${type ? `?element_type=${type}` : ""}`),

  upload: async (files: File[]): Promise<UploadResult> => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<UploadResult>("/papers", { method: "POST", body: form });
  },
  deletePaper: (id: string) => request<void>(`/papers/${id}`, { method: "DELETE" }),
  reingest: (id: string) => request<{ paper_id: string }>(`/papers/${id}/reingest`, { method: "POST" }),

  // ---- 会话持久化 ----
  createSession: (paper_ids: string[] = [], title = "") =>
    request<Session>("/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paper_ids, title }),
    }),
  listSessions: () => request<Session[]>("/sessions"),
  getSession: (id: string) => request<SessionDetail>(`/sessions/${id}`),
  deleteSession: (id: string) => request<{ deleted: string }>(`/sessions/${id}`, { method: "DELETE" }),

  presets: () => request<Preset[]>("/chat/presets"),

  // ---- 用户反馈闭环 ----
  submitFeedback: (payload: {
    session_id?: string;
    message_id?: string;
    question: string;
    answer: string;
    rating: "up" | "down";
    comment?: string;
    /** Bad Case 错误类型，仅在点踩时有意义 */
    error_type?: string;
    paper_ids?: string[];
  }) =>
    request<FeedbackOut>("/chat/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  feedbackStats: () => request<FeedbackStats>("/chat/feedback/stats"),
  feedbackBadCases: (limit = 50) =>
    request<FeedbackRecord[]>(`/chat/feedback/bad-cases?limit=${limit}`),

  bibtex: (paperId: string) => requestText(`/export/bibtex/${paperId}`),

  exportDocx: (payload: { title: string; messages: { role: string; content: string }[] }) =>
    requestBlob("/export/docx", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  ask: (payload: {
    question: string;
    paper_ids: string[];
    session_id?: string;
    history: { role: "user" | "assistant"; content: string }[];
    preset?: string;
  }) =>
    request<ChatResponse>("/chat/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  compare: (paper_ids: string[]) =>
    request<CompareResponse>("/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paper_ids }),
    }),

  devlogs: (params: { kind?: string; paper_id?: string; limit?: number } = {}) => {
    const qs = new URLSearchParams();
    if (params.kind) qs.set("kind", params.kind);
    if (params.paper_id) qs.set("paper_id", params.paper_id);
    if (params.limit) qs.set("limit", String(params.limit));
    const s = qs.toString();
    return request<{ total: number; items: DevLogRecord[] }>(`/devlogs${s ? `?${s}` : ""}`);
  },
  // ---- Prompt 版本管理 ----
  promptVersions: () => request<PromptVersionList>("/prompts/versions"),
  currentPromptVersion: () => request<{ version: string }>("/prompts/current"),

  // ---- 研读项目持久化 ----
  createProject: (payload: {
    name?: string;
    description?: string;
    paper_ids?: string[];
    session_ids?: string[];
  }) =>
    request<Project>("/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listProjects: (limit = 50) => request<Project[]>(`/projects?limit=${limit}`),
  getProject: (id: string) => request<ProjectDetail>(`/projects/${id}`),
  updateProject: (
    id: string,
    payload: {
      name?: string;
      description?: string;
      paper_ids?: string[];
      session_ids?: string[];
    },
  ) =>
    request<Project>(`/projects/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  deleteProject: (id: string) => request<{ deleted: string }>(`/projects/${id}`, { method: "DELETE" }),
  addAnnotation: (
    projectId: string,
    payload: { content: string; paper_id?: string; target_type?: string; target_id?: string },
  ) =>
    request<ProjectAnnotation>(`/projects/${projectId}/annotations`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listAnnotations: (projectId: string) =>
    request<ProjectAnnotation[]>(`/projects/${projectId}/annotations`),
  deleteAnnotation: (id: string) =>
    request<{ deleted: string }>(`/annotations/${id}`, { method: "DELETE" }),

  devlogStats: () => request<{ total: number; by_kind: Record<string, number> }>("/devlogs/stats"),
  exportDevlogs: (limit = 200) =>
    request<{ markdown: string }>(`/devlogs/export?limit=${limit}`).then((r) => r.markdown),

  // ---- 仓库文档（评测报告 / Prompt 日志）----
  // 为什么走后端而不在前端直接 import markdown：数字只有一处真相。
  // 重跑评测后报告文件变了，页面自动跟着变，不会出现「页面写 1.000、报告写 0.875」的分裂。
  listDocs: () => request<DocMeta[]>("/docs"),
  getDoc: (docId: string) => request<DocContent>(`/docs/${docId}`),

  // ---- 科研工作流（审阅文献 / 进行分析 / 绘制科学数据 / 提交可编辑论文）----
  workflowPresets: () => request<WorkflowPreset[]>("/workflow/presets"),
  workflowIntake: (message: string, current?: Record<string, unknown>) =>
    request<WorkflowIntakeState>("/workflow/intake", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, current: current ?? {} }),
    }),
  workflowDeliverZip: (payload: WorkflowDeliverPayload) =>
    requestBlob("/workflow/deliver/zip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  workflowFormulaFigure: (payload: FormulaFigurePayload) =>
    request<FormulaFigureResult>("/workflow/formula-figure", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  workflowInnovationScan: (payload: InnovationScanPayload) =>
    request<InnovationScanResult>("/workflow/innovation-scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};

export interface FormulaFigurePayload {
  formula?: string;
  mechanism?: string | null;
  values?: Record<string, unknown>;
  spec?: Record<string, unknown>;
  title?: string;
}

export interface FormulaFigureResult {
  version: string;
  mechanism: string;
  mechanism_label: string;
  title: string;
  formula: string;
  schematic: boolean;
  svg: string;
  sha256: string;
  width: number;
  height: number;
  n_objects: number;
  caption: string;
  example: {
    inputs: Record<string, unknown>;
    steps: Array<{ label: string; expr: string; value: unknown }>;
    result: unknown;
    checks: string[];
    boundary: string;
  };
}

export interface InnovationScanPayload {
  method_text: string;
  formulas?: string[];
  ablations?: Array<Record<string, unknown>>;
  evidence_blocks?: Array<Record<string, unknown> | string>;
  title?: string;
}

export interface InnovationCandidate {
  id: string;
  kind: string;
  sentence: string;
  source: string;
  score: number;
  level: string;
  mechanisms?: string[];
  evidence_ids?: string[];
  cautions?: string[];
}

export interface InnovationScanResult {
  version: string;
  ok: boolean;
  title: string;
  advisory_only: boolean;
  note: string;
  stats: { units: number; candidates: number; formulas: number; ablations: number; evidence_anchors: number };
  decisive: {
    reader_question: string;
    main_message: string;
    mechanism: string;
    operation: { encoding: string; evidence_status: string; source: string };
  } | null;
  candidates: InnovationCandidate[];
  method_graph: {
    nodes: Array<{ id: string; label: string; source: string; emphasis: string; representation: string }>;
    edges: Array<{ id: string; from: string; to: string; kind: string; meaning: string }>;
  };
  omit: Array<{ item: string; reason: string; source: string }>;
  review_focus: Array<{ region: string; question: string }>;
  cautions: string[];
}

export interface WorkflowPreset {
  id: string;
  title: string;
  prompt: string;
  stage: string;
}

export interface WorkflowIntakeState {
  version: string;
  contract: string;
  intake: Record<string, unknown>;
  complete: boolean;
  missing_fields: string[];
  questions: string[];
}

export interface WorkflowDeliverPayload {
  intake: Record<string, unknown> | string;
  sections: Array<{ heading: string; body: string }> | Record<string, string>;
  evidence_blocks?: unknown[];
  support_bank?: Record<string, unknown>;
  results_validation?: Record<string, unknown>;
  evidence_ledger?: Record<string, unknown>;
  literature_review?: Record<string, unknown>;
  figure_story?: Record<string, unknown>;
  figure_svg?: string;
  figure_caption?: string;
  references?: string[];
}

export function pdfFileUrl(paperId: string, page?: number): string {
  const base = `${API_BASE}/papers/${paperId}/file`;
  return page ? `${base}#page=${page}` : base;
}

/** 对比表 CSV 导出地址：后端返回 attachment，直接用 <a download> 触发即可 */
export function compareCsvUrl(paperIds: string[]): string {
  const qs = paperIds.map((id) => `paper_ids=${encodeURIComponent(id)}`).join("&");
  return `${API_BASE}/compare/export?${qs}`;
}
