"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { Activity } from "@/components/agents/activity";
import { Masthead } from "@/components/masthead";
import { ChatPanel } from "@/components/chat/chat-panel";
import { EvidencePanel } from "@/components/research/evidence-panel";
import { RelatedPanel } from "@/components/research/related-panel";
import { SourceItem } from "@/components/research/source-item";
import { useEvents } from "@/hooks/use-events";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";
import type { ResearchProject } from "@/types/api";

const STATUS: Record<string, string> = {
  researched: "Research finished, but no report was written.",
  completed: "Research finished. The report passed review.",
  completed_with_limitations: "Research finished. The report has limitations, listed in it.",
  cancelled: "Research was cancelled. Sources already saved are kept.",
  interrupted: "Research was interrupted. Resume it to continue from its last step.",
};

/** Upper bound, before retries: two searches per task, then page extraction. */
function maxCredits({ research_depth, source_limit, include_web }: ResearchProject["config"]) {
  if (include_web === false) return 0;
  const [most, cap] = { quick: [3, 5], standard: [5, 15], comprehensive: [8, 50] }[research_depth];
  const sources = Math.min(source_limit, cap);
  const tasks = Math.min(most, source_limit);
  // Each task's pages are billed in separate groups of five.
  const first = tasks * 2 + tasks + Math.floor(sources / 5);
  // Each follow-up round adds at most one task per planned task: two searches and one extraction.
  const rounds = { quick: 0, standard: 1, comprehensive: 2 }[research_depth];
  return first + rounds * tasks * 3;
}

export function SourceExplorer({ id }: { id: string }) {
  const project = useResource(useCallback((s: AbortSignal) => api.project(id, s), [id]));
  const activity = useResource(useCallback((s: AbortSignal) => api.activity(id, s), [id]));
  const sources = useResource(useCallback((s: AbortSignal) => api.sources(id, s), [id]));
  const evidence = useResource(useCallback((s: AbortSignal) => api.evidence(id, s), [id]));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { reload: reloadActivity } = activity;
  const { reload: reloadSources } = sources;
  const { reload: reloadEvidence } = evidence;
  const refresh = useCallback(() => {
    reloadActivity();
    reloadSources();
    reloadEvidence();
  }, [reloadActivity, reloadSources, reloadEvidence]);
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
      <Masthead>
        <Link className="plain" href="/">
          All questions
        </Link>
      </Masthead>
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
              ) : status === "interrupted" ? (
                <button className="primary" onClick={() => act(api.resume)} disabled={busy}>
                  Resume research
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
                  {maxCredits(project.data.config) > 0
                    ? `Sends this question and passages to Groq, and searches to Tavily. Uses up to ${maxCredits(project.data.config)} Tavily credits, before retries.`
                    : "Sends this question and passages from your documents to Groq. The web is not searched."}
                </span>
              )}
            </div>
            <div role="status">
              {running && <p>Research is running. Checking evidence can take several minutes.</p>}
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
            {status?.startsWith("completed") && (
              <p>
                <Link className="primary" href={`/research/${id}/report`}>
                  Read the report
                </Link>
              </p>
            )}
            {activity.data && <Activity data={activity.data} />}
            {evidence.error && <p className="alert">{evidence.error}</p>}
            {evidence.data && <EvidencePanel data={evidence.data} />}
            <ChatPanel projectId={id} ready={(sources.data?.length ?? 0) > 0 && !running} />
            <RelatedPanel projectId={id} />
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
