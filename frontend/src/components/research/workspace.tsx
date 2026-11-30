"use client";

import { SavedQuestions } from "@/components/research/saved-questions";
import { Composer } from "@/components/research/composer";
import { SystemPanel } from "@/components/research/system-panel";
import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";

export function Workspace() {
  const projects = useResource(api.projects);
  const status = useResource(api.status);
  return (
    <div className="shell">
      <header className="masthead">
        <p>ResearchPilot AI</p>
      </header>
      <main className="columns">
        <Composer onSaved={projects.reload} />
        <aside>
          <SavedQuestions {...projects} />
          <SystemPanel {...status} />
        </aside>
      </main>
    </div>
  );
}
