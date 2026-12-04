"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Masthead } from "@/components/masthead";
import { FeedbackForm } from "@/components/reports/feedback-form";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";
import type { Report, ReportSection } from "@/types/api";

const ORIGIN = { generated: "Written by the agents", edited: "Edited", regenerated: "Partly rewritten" };

function Markdown({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      // Only citations link anywhere: model text is never trusted with URLs.
      components={{
        a: ({ href, children }) =>
          href?.startsWith("#ref-") ? (
            <a className="cite" href={href}>
              {children}
            </a>
          ) : (
            <>{children}</>
          ),
        img: () => null,
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

function Section({
  id,
  section,
  report,
  onSaved,
}: {
  id: string;
  section: ReportSection;
  report: Report;
  onSaved: (r: Report) => void;
}) {
  const [mode, setMode] = useState<"read" | "edit" | "regenerate">("read");
  const [draft, setDraft] = useState(section.content);
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const Heading = section.level === 2 ? "h2" : "h3";

  async function save(action: () => Promise<Report>) {
    setBusy(true);
    setError(null);
    try {
      onSaved(await action());
      setMode("read");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section id={section.id} className={`report-section level-${section.level}`}>
      <Heading>{section.heading}</Heading>
      {mode === "edit" ? (
        <div className="editor no-print">
          <label htmlFor={`edit-${section.id}`}>
            Cite claims as [C1]. Numbers must match a cited claim.
          </label>
          <textarea
            id={`edit-${section.id}`}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            rows={10}
          />
          <details>
            <summary>Claims you can cite ({report.claims.length})</summary>
            <ul className="claim-list">
              {report.claims.map((c) => (
                <li key={c.token}>
                  <strong>[{c.token}]</strong> {c.statement} <span className="muted">({c.status})</span>
                </li>
              ))}
            </ul>
          </details>
        </div>
      ) : (
        section.display && <Markdown text={section.display} />
      )}
      {mode === "regenerate" && (
        <div className="editor no-print">
          <label htmlFor={`regen-${section.id}`}>What should change? (optional)</label>
          <input
            id={`regen-${section.id}`}
            value={instruction}
            maxLength={500}
            onChange={(e) => setInstruction(e.target.value)}
          />
        </div>
      )}
      {section.editable && (
        <div className="actions no-print">
          {mode === "read" ? (
            <>
              <button
                className="plain"
                onClick={() => {
                  setDraft(section.content);
                  setMode("edit");
                }}
              >
                Edit
              </button>
              <button className="plain" onClick={() => setMode("regenerate")}>
                Rewrite with AI
              </button>
            </>
          ) : (
            <>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  save(() =>
                    mode === "edit"
                      ? api.editSection(id, section.id, draft)
                      : api.regenerateSection(id, section.id, instruction),
                  )
                }
              >
                {busy ? "Saving…" : mode === "edit" ? "Save section" : "Rewrite section"}
              </button>
              <button className="plain" disabled={busy} onClick={() => setMode("read")}>
                Cancel
              </button>
            </>
          )}
        </div>
      )}
      {error && (
        <p className="alert no-print" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export function ReportView({ id }: { id: string }) {
  const project = useResource(useCallback((s: AbortSignal) => api.project(id, s), [id]));
  const loaded = useResource(useCallback((s: AbortSignal) => api.report(id, s), [id]));
  const [saved, setSaved] = useState<Report | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const report = saved ?? loaded.data;
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 60rem)");
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  async function download() {
    setNotice(null);
    try {
      const response = await fetch(api.exportUrl(id), { credentials: "include" });
      if (!response.ok) throw new Error(`The download failed (${response.status}).`);
      const url = URL.createObjectURL(await response.blob());
      const link = Object.assign(document.createElement("a"), {
        href: url,
        download: `report-v${report?.version}.md`,
      });
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setNotice((e as Error).message);
    }
  }

  const review = report?.review;
  return (
    <div className="shell report">
      <Masthead className="no-print">
        <Link className="plain" href={`/research/${id}`}>
          Research activity and sources
        </Link>
      </Masthead>
      {!report ? (
        <p className={loaded.error ? "alert" : "muted"}>{loaded.error ?? "Loading…"}</p>
      ) : (
        <div className="report-layout">
          <nav className="toc no-print" aria-label="Contents">
            <details open={wide} key={String(wide)}>
            <summary>Contents</summary>
            <ol>
              {report.sections.map((s) => (
                <li key={s.id} className={`level-${s.level}`}>
                  <a href={`#${s.id}`}>{s.heading}</a>
                </li>
              ))}
              <li className="level-2">
                <a href="#references">References</a>
              </li>
            </ol>
            </details>
          </nav>
          <main>
            <h1>{project.data?.title ?? "Research report"}</h1>
            <p className="muted">
              Version {report.version} of {report.versions}. {ORIGIN[report.origin]},{" "}
              {new Date(report.created_at).toLocaleString()}.{" "}
              {review
                ? review.approved
                  ? "Passed the automatic review."
                  : "Did not pass the automatic review. See Research limitations."
                : "Not reviewed since it was changed."}
            </p>
            <div className="actions no-print">
              <button className="primary" onClick={download}>
                Download Markdown
              </button>
              <button className="plain" onClick={() => window.print()}>
                Print or save as PDF
              </button>
            </div>
            {notice && <p className="alert">{notice}</p>}
            {report.sections.map((s) => (
              <Section key={`${report.version}-${s.id}`} id={id} section={s} report={report} onSaved={setSaved} />
            ))}
            <section id="references" className="report-section level-2">
              <h2>References</h2>
              {report.references.length === 0 ? (
                <p className="muted">No sources are cited.</p>
              ) : (
                <ol className="references">
                  {report.references.map((r) => (
                    <li key={r.number} id={`ref-${r.number}`} value={r.number}>
                      {r.url && /^https?:\/\//i.test(r.url) ? (
                        <a className="plain" href={r.url} target="_blank" rel="noopener noreferrer">
                          {r.title}
                        </a>
                      ) : (
                        r.title
                      )}
                      . {r.publisher}, {r.published_at ?? "date unknown"}
                      {r.pages.length > 0 && `, ${r.pages.length > 1 ? "pages" : "page"} ${r.pages.join(", ")}`}
                      .{" "}
                      <span className="muted">
                        Retrieved {new Date(r.retrieved_at).toLocaleDateString()}.
                      </span>{" "}
                      <Link className="plain no-print" href={`/research/${id}#source-${r.source_id}`}>
                        Saved text
                      </Link>
                    </li>
                  ))}
                </ol>
              )}
            </section>
            {/* Keyed by version: feedback belongs to one version of the report. */}
            <FeedbackForm key={report.version} projectId={id} version={report.version} />
          </main>
        </div>
      )}
    </div>
  );
}
