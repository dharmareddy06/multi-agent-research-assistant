"use client";

import Link from "next/link";
import { useCallback } from "react";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";

const STATUS: Record<string, string> = {
  verified: "verified",
  partially_supported: "partly supported",
};

export function RelatedPanel({ projectId }: { projectId: string }) {
  const { data } = useResource(useCallback((s: AbortSignal) => api.related(projectId, s), [projectId]));
  if (!data || data.length === 0) return null; // nothing earlier is related, or the models are busy
  return (
    <section className="related">
      <h2>From your earlier research</h2>
      <p className="muted">
        Findings checked for other questions, with the date they were checked. They were not checked
        again for this question and are not used in its report.
      </p>
      <ul>
        {data.map((r) => (
          <li key={r.claim_id}>
            <p>{r.statement}</p>
            <p className="muted">
              {STATUS[r.status] ?? r.status}, checked{" "}
              {r.checked_at ? new Date(r.checked_at).toLocaleDateString() : "on an unknown date"} for{" "}
              <Link className="plain" href={`/research/${r.project_id}`}>
                {r.project_title}
              </Link>
              . Source: {r.source_title}, {r.publisher}
              {r.published_at && `, ${r.published_at}`}.
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
