export type Depth = "quick" | "standard" | "comprehensive";

export type ResearchCreate = {
  query: string;
  research_depth: Depth;
  source_limit: number;
  time_range: { from: string | null; to: string | null } | null;
};

export type ResearchProject = {
  id: string;
  title: string;
  query: string;
  config: Omit<ResearchCreate, "query">;
  status: string;
  created_at: string;
};

export type SystemStatus = {
  api: { ok: boolean };
  database: { ok: boolean; pgvector: string | null };
  search: { provider: string; configured: boolean };
  llm: { provider: string; model: string; configured: boolean };
};

export type LLMTest = { ok: boolean; model: string; input_tokens: number; output_tokens: number };

export type Source = {
  id: string;
  url: string;
  title: string;
  publisher: string;
  author: string | null;
  published_at: string | null;
  retrieved_at: string;
  source_type: string;
  authority: "high" | "medium" | "low";
  relevance_score: number;
  snippet: string;
};

export type SourceDetail = Source & { extracted_text: string };

export type CollectionResult = {
  found: number;
  saved: number;
  reused: number;
  duplicates: number;
  failed: { url: string; reason: string }[];
  warnings: string[];
};
