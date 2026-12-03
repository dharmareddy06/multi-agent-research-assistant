"use client";

import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api } from "@/services/api";

/** Only paths on this site, so a crafted link cannot send people elsewhere after sign-in. */
function safeNext(value: string | null) {
  return value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\")
    ? value
    : "/";
}

export function LoginForm() {
  const next = safeNext(useSearchParams().get("next"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await api.login(String(data.get("email") ?? ""), String(data.get("password") ?? ""));
      window.location.assign(next);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="shell">
      <header className="masthead">
        <p>ResearchPilot AI</p>
      </header>
      <main className="login">
        <h1>Sign in</h1>
        <form onSubmit={submit} className="fields">
          <label>
            Email
            <input name="email" type="email" autoComplete="username" required />
          </label>
          <label>
            Password
            <input name="password" type="password" autoComplete="current-password" required />
          </label>
          <div className="actions">
            <button className="primary" disabled={busy}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </div>
          <p className="alert" role="alert">
            {error}
          </p>
        </form>
        <p className="muted">
          Accounts are created by the person who runs this app. There is no sign-up page.
        </p>
      </main>
    </div>
  );
}
