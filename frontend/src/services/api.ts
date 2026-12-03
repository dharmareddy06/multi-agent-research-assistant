import type {
  Activity,
  LLMTest,
  ResearchCreate,
  Report,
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
    response = await fetch(BASE + path, { cache: "no-store", ...init });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new Error(`Cannot reach the API at ${BASE}. Start the backend, then try again.`);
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
