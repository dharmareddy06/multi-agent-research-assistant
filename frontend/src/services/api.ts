import type {
  Activity,
  LLMTest,
  ResearchCreate,
  ResearchProject,
  Source,
  SourceDetail,
  SystemStatus,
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
  return response.json();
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
  testLLM: () => request<LLMTest>("/api/system/llm-test", { method: "POST" }),
};
