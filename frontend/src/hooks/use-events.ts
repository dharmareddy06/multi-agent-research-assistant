"use client";

import { useEffect } from "react";

const PROGRESS = [
  "research_started",
  "agent_started",
  "agent_completed",
  "agent_failed",
  "plan_created",
  "task_skipped",
  "report_created",
  "research_resumed",
];
const TERMINAL = [
  "research_completed",
  "research_failed",
  "research_cancelled",
  "research_interrupted",
];

/** Calls `onChange` when a running job reports something. It must be a stable function. */
export function useEvents(url: string, active: boolean, onChange: () => void) {
  useEffect(() => {
    if (!active) return;
    const source = new EventSource(url, { withCredentials: true });
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Several events often arrive together; refresh once for all of them.
    const changed = () => {
      clearTimeout(timer);
      timer = setTimeout(onChange, 150);
    };
    const ended = () => {
      source.close();
      changed();
    };
    PROGRESS.forEach((name) => source.addEventListener(name, changed));
    TERMINAL.forEach((name) => source.addEventListener(name, ended));
    // EventSource reconnects by itself. Refresh too, in case the run ended meanwhile.
    source.onerror = changed;
    return () => {
      clearTimeout(timer);
      source.close();
    };
  }, [url, active, onChange]);
}
