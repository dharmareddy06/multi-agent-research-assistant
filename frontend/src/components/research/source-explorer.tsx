"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { Activity } from "@/components/agents/activity";
import { SourceItem } from "@/components/research/source-item";
import { useEvents } from "@/hooks/use-events";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";
import type { ResearchProject } from "@/types/api";

const STATUS: Record<string, string> = {
  researched: "Research finished. The sources are ready.",
  cancelled: "Research was cancelled. Sources already saved are kept.",
};

/** Upper bound, before retries: two searches per task, then page extraction. */
function maxCredits({ research_depth, source_limit }: ResearchProject["config"]) {
  const [most, cap] = { quick: [3, 5], standard: [5, 15], comprehensive: [8, 50] }[research_depth];
  const sources = Math.min(source_limit, cap);
  const tasks = Math.min(most, source_limit);
  // Each task's pages are billed in separate groups of five.
  return tasks * 2 + tasks + Math.floor(sources / 5);
}

export function SourceExplorer({ id }: { id: string }) {
  const project = useResource(useCallback((s: AbortSignal) => api.project(id, s), [id]));
  const activity = useResource(useCallback((s: AbortSignal) => api.activity(id, s), [id]));
  const sources = useResource(useCallback((s: AbortSignal) => api.sources(id, s), [id]));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { reload: reloadActivity } = activity;
  const { reload: reloadSources } = sources;
  const refresh = useCallback(() => {
    reloadActivity();
    reloadSources();
  }, [reloadActivity, reloadSources]);
  const status = activity.data?.status;
  const running = status === "running";
  useEvents(api.eventsUrl(id), running, refresh);

  async function act(action: (id: string) => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action(id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      refresh();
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
              {running ? (
                <button className="primary" onClick={() => act(api.cancel)} disabled={busy}>
                  Cancel research
                </button>
              ) : (
                <button
                  className="primary"
                  onClick={() => act(api.start)}
                  disabled={busy || !activity.data}
                >
                  {status && status !== "draft" ? "Run research again" : "Start research"}
                </button>
              )}
              {!running && (
                <span className="muted">
                  Sends this question to Groq and the planned searches to Tavily. Uses up to{" "}
                  {maxCredits(project.data.config)} Tavily credits, before retries.
                </span>
              )}
            </div>
            <div role="status">
              {running && <p>Research is running.</p>}
              {status && STATUS[status] && <p>{STATUS[status]}</p>}
              {activity.data?.error && <p className="alert">{activity.data.error}</p>}
              {error && <p className="alert">{error}</p>}
              {activity.error && (
                <p className="alert">
                  {activity.error}{" "}
                  <button className="plain" onClick={refresh}>
                    Try again
                  </button>
                </p>
              )}
            </div>
            {activity.data && <Activity data={activity.data} />}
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
                <p className="muted">
                  {running ? "None saved yet." : "No sources yet. Start research to find them."}
                </p>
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
