import Link from "next/link";
import type { ResearchProject } from "@/types/api";

type Props = {
  data: ResearchProject[] | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
};

export function SavedQuestions({ data, error, loading, reload }: Props) {
  return (
    <section className="saved">
      <h2>Saved questions</h2>
      {error ? (
        <>
          <p className="alert">{error}</p>
          <button className="plain" onClick={reload} disabled={loading}>
            Try again
          </button>
        </>
      ) : !data ? (
        <p className="muted">Loading…</p>
      ) : data.length === 0 ? (
        <p className="muted">Nothing saved yet. Write your first question.</p>
      ) : (
        <ul>
          {data.map((p) => (
            <li key={p.id}>
              <Link className="plain" href={`/research/${p.id}`}>
                {p.title}
              </Link>
              {p.has_report && (
                <>
                  {" "}
                  <Link className="plain report-link" href={`/research/${p.id}/report`}>
                    Report
                  </Link>
                </>
              )}
              <p className="muted">
                {p.status[0].toUpperCase() + p.status.slice(1).replaceAll("_", " ")},{" "}
                {p.config.research_depth}, saved {new Date(p.created_at).toLocaleDateString()}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
