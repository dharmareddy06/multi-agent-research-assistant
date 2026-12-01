"use client";

import { useState, type ChangeEvent } from "react";
import { api } from "@/services/api";
import { useResource } from "@/hooks/use-resource";
import type { ResearchDocument } from "@/types/api";

const MAX_MB = 20;

type Props = { selected: string[]; onChange: (ids: string[]) => void };

export function DocumentPicker({ selected, onChange }: Props) {
  const documents = useResource(api.documents);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const files = [...(input.files ?? [])];
    setBusy(true);
    setMessage(null);
    const added: string[] = [];
    const problems: string[] = [];
    for (const file of files) {
      try {
        if (file.size > MAX_MB * 1024 * 1024) throw new Error(`Files can be at most ${MAX_MB} MB.`);
        added.push((await api.upload(file)).id);
      } catch (e) {
        problems.push(`${file.name}: ${(e as Error).message}`);
      }
    }
    onChange([...new Set([...selected, ...added])]);
    setMessage(problems.length ? { text: problems.join(" "), error: true } : null);
    setBusy(false);
    input.value = "";
    documents.reload();
  }

  async function remove(doc: ResearchDocument) {
    setConfirming(null);
    setMessage(null);
    try {
      await api.deleteDocument(doc.id);
      onChange(selected.filter((id) => id !== doc.id));
      setMessage({ text: `Deleted ${doc.filename}.`, error: false });
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true });
    }
    documents.reload();
  }

  return (
    <fieldset className="documents">
      <legend>Documents to research</legend>
      {documents.error ? (
        <p className="alert">{documents.error}</p>
      ) : documents.data?.length ? (
        <ul>
          {documents.data.map((d) => (
            <li key={d.id}>
              <label>
                <input
                  type="checkbox"
                  checked={selected.includes(d.id)}
                  onChange={(e) =>
                    onChange(
                      e.target.checked ? [...selected, d.id] : selected.filter((id) => id !== d.id),
                    )
                  }
                />
                <span>
                  {d.filename}
                  {d.page_count !== null && (
                    <span className="muted">
                      {" "}
                      ({d.page_count} {d.page_count === 1 ? "page" : "pages"})
                    </span>
                  )}
                </span>
              </label>
              {confirming === d.id ? (
                <span className="confirm">
                  <button type="button" className="plain" onClick={() => remove(d)}>
                    Delete permanently
                  </button>
                  <button type="button" className="plain" onClick={() => setConfirming(null)}>
                    Keep
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  className="plain"
                  aria-label={`Delete ${d.filename}`}
                  onClick={() => setConfirming(d.id)}
                >
                  Delete
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      <label className="upload">
        {busy ? "Reading files…" : "Add PDF, DOCX, TXT or MD files, up to 20 MB each"}
        <input
          type="file"
          multiple
          accept=".pdf,.docx,.txt,.md"
          disabled={busy}
          onChange={upload}
        />
      </label>
      <p className={message?.error ? "alert" : undefined} role="status">
        {message?.text}
      </p>
    </fieldset>
  );
}
