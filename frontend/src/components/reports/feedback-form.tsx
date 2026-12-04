"use client";

import { useCallback, useState, type FormEvent } from "react";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";

const LABELS = ["", "Not useful", "Weak", "Acceptable", "Good", "Excellent"];

export function FeedbackForm({ projectId, version }: { projectId: string; version: number }) {
  const current = useResource(useCallback((s: AbortSignal) => api.feedback(projectId, s), [projectId]));
  const [rating, setRating] = useState<number | null>(null);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const chosen = rating ?? current.data?.rating ?? null;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (chosen === null) {
      setMessage({ text: "Choose a rating first.", error: true });
      return;
    }
    const comment = String(new FormData(event.currentTarget).get("comment") ?? "");
    try {
      await api.giveFeedback(projectId, chosen, comment);
      setMessage({ text: "Feedback saved.", error: false });
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true });
    }
  }

  return (
    <form className="feedback no-print" onSubmit={submit}>
      <fieldset>
        <legend>How useful is this report?</legend>
        <div className="rating">
          {[1, 2, 3, 4, 5].map((n) => (
            <label key={n}>
              <input
                type="radio"
                name="rating"
                value={n}
                checked={chosen === n}
                onChange={() => setRating(n)}
              />
              {n} <span className="muted">{LABELS[n]}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <label htmlFor="feedback-comment">What should be better? (optional)</label>
      <textarea
        id="feedback-comment"
        name="comment"
        rows={3}
        maxLength={2000}
        defaultValue={current.data?.comment ?? ""}
        key={current.data?.comment ?? "empty"}
      />
      <div className="actions">
        <button className="primary">Save feedback</button>
        <span className="muted">Applies to version {version}.</span>
      </div>
      <p className={message?.error ? "alert" : undefined} role="status">
        {message?.text}
      </p>
    </form>
  );
}
