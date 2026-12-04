export type Depth = "quick" | "standard" | "comprehensive";

export type ResearchCreate = {
  query: string;
  research_depth: Depth;
  source_limit: number;
  time_range: { from: string | null; to: string | null } | null;
  source_types?: string[];
  include_web?: boolean;
  document_ids?: string[];
};

export type ResearchProject = {
  id: string;
  title: string;
  query: string;
  config: Omit<ResearchCreate, "query">;
  status: string;
  created_at: string;
  has_report?: boolean;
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
  url: string | null;
  document_id: string | null;
  title: string;
  publisher: string;
  author: string | null;
  published_at: string | null;
  retrieved_at: string;
  source_type: string;
  authority: "high" | "medium" | "low";
  relevance_score: number | null;
  snippet: string;
};

export type SourceDetail = Source & { extracted_text: string };

export type Task = {
  id: string;
  key: string;
  task_name: string;
  question: string;
  search_query: string;
  priority: string;
  depends_on: string[];
  status: string;
  round: number;
  error: string | null;
  sources: number;
};

export type CollectionOutput = {
  found: number;
  saved: number;
  reused: number;
  duplicates: number;
  failed: { url: string; reason: string }[];
  warnings: string[];
};

export type AgentRun = {
  id: string;
  task_id: string | null;
  agent_name: string;
  status: string;
  output: CollectionOutput | Record<string, unknown> | null;
  error: string | null;
  tokens_used: number;
  execution_time: number | null;
};

export type Activity = {
  status: string;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  tasks_completed: number;
  tasks_total: number | null;
  tasks: Task[];
  runs: AgentRun[];
};

export type ResearchDocument = {
  id: string;
  filename: string;
  mime_type: string;
  page_count: number | null;
  created_at: string;
};

export type Evidence = {
  id: string;
  stance: "supports" | "contradicts" | "context";
  passage: string;
  page_number: number | null;
  source_id: string;
  source_title: string;
  publisher: string;
  url: string | null;
};

export type Claim = {
  id: string;
  statement: string;
  kind: "fact" | "opinion" | "prediction";
  verification_status: string;
  issues: string[];
  evidence: Evidence[];
};

export type TaskEvidence = {
  task_id: string;
  task_name: string;
  question: string;
  round: number;
  contradictions: string[];
  gaps: string[];
  claims: Claim[];
};

export type ReportSection = {
  id: string;
  heading: string;
  level: number;
  editable: boolean;
  content: string;
  display: string;
};

export type Reference = {
  number: number;
  source_id: string;
  title: string;
  publisher: string;
  url: string | null;
  published_at: string | null;
  retrieved_at: string;
  pages: number[];
};

export type ReviewIssue = { type: string; section: string; description: string; instruction: string };

export type Report = {
  id: string;
  version: number;
  versions: number;
  origin: "generated" | "edited" | "regenerated";
  created_at: string;
  review: { approved: boolean; issues: ReviewIssue[] } | null;
  sections: ReportSection[];
  references: Reference[];
  claims: { token: string; statement: string; status: string }[];
};

export type AgentMetrics = {
  agent: string;
  runs: number;
  failed: number;
  interrupted: number;
  failure_rate: number;
  avg_seconds: number | null;
  avg_tokens: number;
  retries: number;
};

export type Metrics = {
  projects: number;
  avg_rating: number | null;
  ratings: number;
  statuses: Record<string, number>;
  running: number;
  reports: number;
  success_rate: number | null;
  avg_run_seconds: number | null;
  tokens: number;
  tokens_per_task: number | null;
  agents: AgentMetrics[];
};

export type ChatCitation = {
  number: number;
  source_id: string;
  title: string;
  publisher: string;
  page: number | null;
  quote: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: ChatCitation[];
  created_at: string;
};

export type RelatedFinding = {
  claim_id: string;
  statement: string;
  status: string;
  project_id: string;
  project_title: string;
  checked_at: string | null;
  source_title: string;
  publisher: string;
  url: string | null;
  published_at: string | null;
  similarity: number;
};

export type ReportFeedback = { rating: number; comment: string; version: number };
