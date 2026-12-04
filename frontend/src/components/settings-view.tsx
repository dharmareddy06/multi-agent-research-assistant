"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Masthead } from "@/components/masthead";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";

export function SettingsView() {
  const account = useResource(api.me);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [confirming, setConfirming] = useState(false);

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const next = String(data.get("new") ?? "");
    if (next !== String(data.get("repeat") ?? "")) {
      setMessage({ text: "The new passwords differ.", error: true });
      return;
    }
    try {
      await api.changePassword(String(data.get("current") ?? ""), next);
      form.reset();
      setMessage({ text: "Password changed. Other browsers were signed out.", error: false });
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true });
    }
  }

  async function signOutEverywhere() {
    await api.logoutAll().catch(() => undefined);
    // A full reload, so nothing of this account stays in memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/login");
  }

  return (
    <div className="shell">
      <Masthead>
        <Link className="plain" href="/">
          All questions
        </Link>
      </Masthead>
      <main className="settings">
        <h1>Settings</h1>
        <p className="muted">Signed in as {account.data?.email ?? "…"}</p>

        <form onSubmit={changePassword} className="fields">
          <h2>Change password</h2>
          <label>
            Current password
            <input name="current" type="password" autoComplete="current-password" required />
          </label>
          <label>
            New password, at least 12 characters
            <input name="new" type="password" autoComplete="new-password" minLength={12} required />
          </label>
          <label>
            Repeat the new password
            <input name="repeat" type="password" autoComplete="new-password" minLength={12} required />
          </label>
          <div className="actions">
            <button className="primary">Change password</button>
          </div>
          <p className={message?.error ? "alert" : undefined} role="status">
            {message?.text}
          </p>
        </form>

        <section>
          <h2>Sessions</h2>
          <p className="muted">Signs out every browser, including this one.</p>
          <div className="actions">
            {confirming ? (
              <>
                <button className="primary" onClick={signOutEverywhere}>
                  Sign out everywhere
                </button>
                <button className="plain" onClick={() => setConfirming(false)}>
                  Cancel
                </button>
              </>
            ) : (
              <button className="plain" onClick={() => setConfirming(true)}>
                Sign out everywhere
              </button>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
