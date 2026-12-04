"use client";

import { useEffect, useState, type ReactNode } from "react";
import { api } from "@/services/api";

export function Masthead({ children, className = "" }: { children?: ReactNode; className?: string }) {
  const [email, setEmail] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.me(controller.signal).then(
      (account) => setEmail(account.email),
      () => undefined, // a 401 already redirects to the sign-in page
    );
    return () => controller.abort();
  }, []);

  async function signOut() {
    await api.logout().catch(() => undefined);
    // A full reload, so nothing of this account stays in memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/login");
  }

  return (
    <header className={`masthead ${className}`}>
      <p>ResearchPilot AI</p>
      <nav className="masthead-links">
        {children}
        {email && (
          <span className="account">
            <a className="plain" href="/settings">
              {email}
            </a>
            <button className="plain" onClick={signOut}>
              Sign out
            </button>
          </span>
        )}
      </nav>
    </header>
  );
}
