"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { SourceItem } from "@/components/research/source-item";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";
import type { CollectionResult } from "@/types/api";

function count(n: number, noun: string) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

function summary(r: CollectionResult) {
  const parts = [`Saved ${count(r.saved, "new source")} from ${count(r.found, "search result")}.`];
  if (r.reused) parts.push(`${count(r.reused, "page")} reused from the last 24 hours.`);
  if (r.duplicates) parts.push(`${count(r.duplicates, "duplicate")} skipped.`);
  return parts.join(" ");
}

export function SourceExplorer({ id }: { id: string }) {
  const project = useResource(useCallback((s: AbortSignal) => api.project(id, s), [id]));
  const sources = useResource(useCallback((s: AbortSignal) => api.sources(id, s), [id]));
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CollectionResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function collect() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.collect(id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      sources.reload();
    }
  }

  return (
    <div className="shell">
      <header className="masthead">
        <p>ResearchPilot AI</p>
        <Link className="plain" href="/">
          All questions
        </Link>
      </header>
      <main className="explorer">
        {project.data ? (
          <h1>{project.data.title}</h1>
        ) : (
          <p className={project.error ? "alert" : "muted"}>{project.error ?? "Loading…"}</p>
        )}
        {project.data && (
          <>
            <div className="actions">
              <button className="primary" onClick={collect} disabled={busy}>
                {busy ? "Finding sources…" : "Find sources"}
              </button>
              <span className="muted">
                Sends this question to Tavily and uses up to{" "}
                {project.data.config.research_depth === "quick"
                  ? 2
                  : 2 +
                    Math.ceil(
                      Math.min(
                        project.data.config.source_limit,
                        project.data.config.research_depth === "standard" ? 15 : 50,
                      ) / 5,
                    )}{" "}
                search credits, before retries.
              </span>
            </div>
            <div role="status">
              {result && <p>{summary(result)}</p>}
              {result?.warnings.map((w) => (
                <p className="alert" key={w}>
                  {w}
                </p>
              ))}
              {error && <p className="alert">{error}</p>}
            </div>
            {result && result.failed.length > 0 && (
              <details className="failed">
                <summary>{count(result.failed.length, "page")} not saved</summary>
                <ul>
                  {result.failed.map((f) => (
                    <li key={f.url}>
                      {f.url}: {f.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <section className="sources">
              <h2>Sources{sources.data ? ` (${sources.data.length})` : ""}</h2>
              {sources.error ? (
                <>
                  <p className="alert">{sources.error}</p>
                  <button className="plain" onClick={sources.reload}>
                    Try again
                  </button>
                </>
              ) : !sources.data ? (
                <p className="muted">Loading…</p>
              ) : sources.data.length === 0 ? (
                <p className="muted">No sources yet. Find sources to start collecting them.</p>
              ) : (
                <ul>
                  {sources.data.map((s) => (
                    <SourceItem key={s.id} projectId={id} source={s} />
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}
