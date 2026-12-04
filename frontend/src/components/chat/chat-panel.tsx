"use client";

import { useCallback, useState, type FormEvent } from "react";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";
import type { ChatMessage } from "@/types/api";

function Message({ message, projectId }: { message: ChatMessage; projectId: string }) {
  return (
    <li className={`message message-${message.role}`}>
      <p className="muted">{message.role === "user" ? "You" : "From the sources"}</p>
      <p>{message.content}</p>
      {message.citations.length > 0 && (
        <ol className="message-sources">
          {message.citations.map((c) => (
            <li key={c.number} value={c.number}>
              <blockquote>{c.quote}</blockquote>
              <p className="muted">
                <a className="plain" href={`/research/${projectId}#source-${c.source_id}`}>
                  {c.title}
                </a>
                , {c.publisher}
                {c.page !== null && `, page ${c.page}`}
              </p>
            </li>
          ))}
        </ol>
      )}
    </li>
  );
}

export function ChatPanel({ projectId, ready }: { projectId: string; ready: boolean }) {
  const loaded = useResource(useCallback((s: AbortSignal) => api.conversation(projectId, s), [projectId]));
  const [added, setAdded] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const messages = [...(loaded.data ?? []), ...added];

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const content = String(new FormData(form).get("question") ?? "").trim();
    if (content.length < 2) return;
    setBusy(true);
    setError(null);
    try {
      const reply = await api.ask(projectId, content);
      setAdded((a) => [...a, ...reply]);
      form.reset();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    setError(null);
    try {
      await api.clearConversation(projectId);
      setAdded([]);
      loaded.reload();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section className="chat">
      <h2>Ask about this research</h2>
      <p className="muted">
        Answers come only from this question&apos;s saved sources, and every quote is checked against
        them. Each question is sent to Groq with the most relevant passages.
      </p>
      {messages.length > 0 && (
        <ol className="messages" aria-live="polite">
          {messages.map((m) => (
            <Message key={m.id} message={m} projectId={projectId} />
          ))}
        </ol>
      )}
      {ready ? (
        <form onSubmit={submit} className="ask">
          <label htmlFor="question">Your question</label>
          <textarea id="question" name="question" rows={2} maxLength={1000} required />
          <div className="actions">
            <button className="primary" disabled={busy}>
              {busy ? "Answering…" : "Ask"}
            </button>
            {messages.length > 0 && (
              <button type="button" className="plain" onClick={clear} disabled={busy}>
                Clear conversation
              </button>
            )}
          </div>
        </form>
      ) : (
        <p className="muted">Run the research first. Questions are answered from its sources.</p>
      )}
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
