"use client";

import { useState, type FormEvent } from "react";
import { DocumentPicker } from "@/components/research/document-picker";
import { api } from "@/services/api";
import type { Depth } from "@/types/api";

const DEPTHS: { value: Depth; label: string; help: string }[] = [
  { value: "quick", label: "Quick", help: "A few searches and a concise synthesis" },
  { value: "standard", label: "Standard", help: "Several research tasks with source verification" },
  { value: "comprehensive", label: "Comprehensive", help: "Deeper investigation, more evidence and review" },
];

const KINDS = [
  ["government", "Government"],
  ["academic", "Academic"],
  ["official", "Intergovernmental bodies"],
  ["news", "News"],
  ["web", "Other websites"],
  ["community", "Forums and social media"],
] as const;

export function Composer({ onSaved }: { onSaved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [documents, setDocuments] = useState<string[]>([]);
  const [web, setWeb] = useState(true);
  const [kinds, setKinds] = useState<string[]>([]);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const text = (name: string) => String(data.get(name) ?? "").trim();
    const from = text("from") || null;
    const to = text("to") || null;
    if (text("query").length < 10) {
      setMessage({ text: "Write a question of at least 10 characters.", error: true });
      return;
    }
    if (from && to && from > to) {
      setMessage({ text: "The start date must be before the end date.", error: true });
      return;
    }
    if (!web && documents.length === 0) {
      setMessage({ text: "Choose web search, at least one document, or both.", error: true });
      return;
    }
    if (documents.length > 10) {
      setMessage({ text: "Choose at most 10 documents.", error: true });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await api.create({
        query: text("query"),
        research_depth: text("depth") as Depth,
        source_limit: Number(text("limit")),
        time_range: from || to ? { from, to } : null,
        include_web: web,
        source_types: web ? kinds : [],
        document_ids: documents,
      });
      form.reset();
      setDocuments([]);
      setWeb(true);
      setKinds([]);
      setMessage({ text: "Question saved.", error: false });
      onSaved();
    } catch (error) {
      setMessage({ text: (error as Error).message, error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="composer" onSubmit={submit}>
      <h1>
        <label htmlFor="query">What do you need evidence on?</label>
      </h1>
      <textarea
        id="query"
        name="query"
        required
        maxLength={4000}
        placeholder="How is generative AI changing software engineering jobs in India?"
      />
      <div className="fields">
        <fieldset>
          <legend>Research depth</legend>
          <div className="depth">
            {DEPTHS.map((d) => (
              <label key={d.value}>
                <input type="radio" name="depth" value={d.value} defaultChecked={d.value === "standard"} />
                <span>
                  <strong>{d.label}</strong>. {d.help}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <DocumentPicker selected={documents} onChange={setDocuments} />
        <label className="check">
          <input type="checkbox" checked={web} onChange={(e) => setWeb(e.target.checked)} />
          Search the web
        </label>
        {web && (
          <fieldset className="kinds">
            <legend>Only these kinds of websites</legend>
            <p className="muted">Leave all unticked to allow every kind.</p>
            <div>
              {KINDS.map(([value, name]) => (
                <label key={value} className="check">
                  <input
                    type="checkbox"
                    checked={kinds.includes(value)}
                    onChange={(e) =>
                      setKinds((k) =>
                        e.target.checked ? [...k, value] : k.filter((x) => x !== value),
                      )
                    }
                  />
                  {name}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="row">
          <label>
            New sources per run
            <input type="number" name="limit" min={1} max={50} defaultValue={15} required />
          </label>
          <label>
            Published after
            <input type="date" name="from" />
          </label>
          <label>
            Published before
            <input type="date" name="to" />
          </label>
        </div>
      </div>
      <div className="actions">
        <button className="primary" disabled={busy}>
          {busy ? "Saving…" : "Save question"}
        </button>
        <span className="muted">Saved as a draft. Open it to start research.</span>
      </div>
      <p className={message?.error ? "alert" : undefined} role="status">
        {message?.text}
      </p>
    </form>
  );
}
