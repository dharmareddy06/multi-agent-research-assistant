"use client";

import { useState } from "react";
import { api } from "@/services/api";
import type { Source } from "@/types/api";

const KIND: Record<string, string> = {
  government: "Government site",
  academic: "Academic site",
  official: "Intergovernmental body",
  news: "News search result",
  community: "Community or social site",
  web: "Website",
  document: "Uploaded document",
};

function day(value: string) {
  // Date-only values must not shift with the viewer's time zone.
  return new Date(`${value}T00:00:00Z`).toLocaleDateString(undefined, {
    timeZone: "UTC",
    dateStyle: "medium",
  });
}

export function SourceItem({ projectId, source: s }: { projectId: string; source: Source }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load(open: boolean) {
    if (!open || text !== null) return;
    setError(null);
    try {
      setText((await api.source(projectId, s.id)).extracted_text);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const safe = s.url !== null && /^https?:\/\//i.test(s.url);
  return (
    <li id={`source-${s.id}`}>
      <h3>
        {safe ? (
          <a className="plain" href={s.url!} target="_blank" rel="noopener noreferrer">
            {s.title}
          </a>
        ) : (
          s.title
        )}
      </h3>
      <p className="muted">
        {s.publisher}. {s.author ?? "Author unknown"}.{" "}
        {s.published_at ? `Published or updated ${day(s.published_at)}` : "Date unknown"}. Retrieved{" "}
        {new Date(s.retrieved_at).toLocaleDateString()}.
      </p>
      <p className="muted">
        {s.document_id
          ? "Uploaded document."
          : `${KIND[s.source_type] ?? s.source_type}, ${s.authority} authority tier.`}
        {s.relevance_score !== null && ` Search relevance ${s.relevance_score.toFixed(2)}.`}
      </p>
      {s.snippet && <blockquote>{s.snippet}</blockquote>}
      <details onToggle={(e) => load(e.currentTarget.open)}>
        <summary>Extracted page text</summary>
        {error ? (
          <p className="alert">{error}</p>
        ) : (
          <pre tabIndex={0}>{text ?? "Loading…"}</pre>
        )}
      </details>
    </li>
  );
}
