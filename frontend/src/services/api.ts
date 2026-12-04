import type {
  Activity,
  ChatMessage,
  LLMTest,
  Metrics,
  ResearchCreate,
  RelatedFinding,
  Report,
  ReportFeedback,
  ResearchDocument,
  ResearchProject,
  Source,
  SourceDetail,
  SystemStatus,
  TaskEvidence,
} from "@/types/api";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    // credentials: the session cookie goes with every request.
    response = await fetch(BASE + path, { cache: "no-store", credentials: "include", ...init });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new Error(`Cannot reach the API at ${BASE}. Start the backend, then try again.`);
  }
  if (response.status === 401 && !path.startsWith("/api/auth/")) {
    const here = window.location.pathname + window.location.search;
    // A full reload, so nothing of the old session stays in memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign(`/login?next=${encodeURIComponent(here)}`);
    return new Promise<T>(() => {}); // the page is going away
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg: string }) => d.msg).join(". ")
          : `The API returned an error (${response.status}).`,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const api = {
  me: (signal?: AbortSignal) => request<{ email: string }>("/api/auth/me", { signal }),
  login: (email: string, password: string) =>
    request<{ email: string }>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    }),
  logout: () => request<void>("/api/auth/logout", { method: "POST" }),
  logoutAll: () => request<void>("/api/auth/logout-all", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/api/auth/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password, new_password }),
    }),
  conversation: (id: string, signal?: AbortSignal) =>
    request<ChatMessage[]>(`/api/research/${encodeURIComponent(id)}/conversation`, { signal }),
  ask: (id: string, content: string) =>
    request<ChatMessage[]>(`/api/research/${encodeURIComponent(id)}/conversation/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    }),
  clearConversation: (id: string) =>
    request<void>(`/api/research/${encodeURIComponent(id)}/conversation`, { method: "DELETE" }),
  related: (id: string, signal?: AbortSignal) =>
    request<RelatedFinding[]>(`/api/research/${encodeURIComponent(id)}/related`, { signal }),
  feedback: (id: string, signal?: AbortSignal) =>
    request<ReportFeedback | null>(`/api/research/${encodeURIComponent(id)}/feedback`, { signal }),
  giveFeedback: (id: string, rating: number, comment: string) =>
    request<ReportFeedback>(`/api/research/${encodeURIComponent(id)}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating, comment }),
    }),
  status: (signal?: AbortSignal) => request<SystemStatus>("/api/system/status", { signal }),
  projects: (signal?: AbortSignal) => request<ResearchProject[]>("/api/research", { signal }),
  create: (data: ResearchCreate) =>
    request<ResearchProject>("/api/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),
  project: (id: string, signal?: AbortSignal) =>
    request<ResearchProject>(`/api/research/${encodeURIComponent(id)}`, { signal }),
  sources: (id: string, signal?: AbortSignal) =>
    request<Source[]>(`/api/research/${encodeURIComponent(id)}/sources`, { signal }),
  source: (id: string, sourceId: string) =>
    request<SourceDetail>(`/api/research/${encodeURIComponent(id)}/sources/${sourceId}`),
  activity: (id: string, signal?: AbortSignal) =>
    request<Activity>(`/api/research/${encodeURIComponent(id)}/agents`, { signal }),
  start: (id: string) =>
    request<ResearchProject>(`/api/research/${encodeURIComponent(id)}/start`, { method: "POST" }),
  resume: (id: string) =>
    request<ResearchProject>(`/api/research/${encodeURIComponent(id)}/resume`, { method: "POST" }),
  metrics: (signal?: AbortSignal) => request<Metrics>("/api/metrics", { signal }),
  cancel: (id: string) =>
    request<ResearchProject>(`/api/research/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  eventsUrl: (id: string) => `${BASE}/api/research/${encodeURIComponent(id)}/events`,
  evidence: (id: string, signal?: AbortSignal) =>
    request<TaskEvidence[]>(`/api/research/${encodeURIComponent(id)}/evidence`, { signal }),
  documents: (signal?: AbortSignal) => request<ResearchDocument[]>("/api/documents", { signal }),
  upload: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<ResearchDocument>("/api/documents/upload", { method: "POST", body });
  },
  deleteDocument: (id: string) => request<void>(`/api/documents/${id}`, { method: "DELETE" }),
  report: (id: string, signal?: AbortSignal) =>
    request<Report>(`/api/research/${encodeURIComponent(id)}/report`, { signal }),
  editSection: (id: string, section: string, content: string) =>
    request<Report>(`/api/research/${encodeURIComponent(id)}/report/sections/${section}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    }),
  regenerateSection: (id: string, section: string, instruction: string) =>
    request<Report>(
      `/api/research/${encodeURIComponent(id)}/report/sections/${section}/regenerate`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ instruction }),
      },
    ),
  exportUrl: (id: string) => `${BASE}/api/research/${encodeURIComponent(id)}/report/export?format=md`,
  testLLM: () => request<LLMTest>("/api/system/llm-test", { method: "POST" }),
};
