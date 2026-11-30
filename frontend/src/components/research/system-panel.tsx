"use client";

import { useState } from "react";
import { api } from "@/services/api";
import type { SystemStatus } from "@/types/api";

type Props = {
  data: SystemStatus | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
};

export function SystemPanel({ data, error, loading, reload }: Props) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ text: string; error: boolean } | null>(null);

  async function test() {
    setBusy(true);
    setResult(null);
    try {
      const r = await api.testLLM();
      setResult({
        text: `${r.model} answered using ${r.input_tokens + r.output_tokens} tokens.`,
        error: false,
      });
    } catch (e) {
      setResult({ text: (e as Error).message, error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="status">
      <h2>Connections</h2>
      {data ? (
        <dl>
          <div>
            <dt>API</dt>
            <dd>Connected</dd>
          </div>
          <div>
            <dt>Database</dt>
            <dd>
              {data.database.ok
                ? `Connected, pgvector ${data.database.pgvector}`
                : "Unavailable. Start PostgreSQL and run the migrations."}
            </dd>
          </div>
          <div>
            <dt>Web search</dt>
            <dd>
              {data.search.configured
                ? "Tavily, key found but not yet tested here"
                : "No key. Add TAVILY_API_KEY to .env and restart the API."}
            </dd>
          </div>
          <div>
            <dt>Language model</dt>
            <dd>
              {data.llm.provider === "fake"
                ? "Using canned test answers, not a real model"
                : data.llm.configured
                  ? `${data.llm.model}, key found but not yet tested here`
                  : "No key. Add GROQ_API_KEY to .env and restart the API."}
            </dd>
          </div>
        </dl>
      ) : (
        <p className={error ? "alert" : "muted"}>{error ?? "Checking…"}</p>
      )}
      <div className="actions">
        <button className="plain" onClick={reload} disabled={loading}>
          Check again
        </button>
        {data?.llm.configured && (
          <button className="plain" onClick={test} disabled={busy}>
            {busy ? "Testing…" : "Test language model"}
          </button>
        )}
      </div>
      <p className={result?.error ? "alert" : undefined} role="status">
        {result?.text}
      </p>
    </section>
  );
}
