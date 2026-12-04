"use client";

import { useResource } from "@/hooks/use-resource";
import { api } from "@/services/api";

const AGENT: Record<string, string> = {
  planner: "Planner",
  web_researcher: "Web researcher",
  indexer: "Indexer",
  document_researcher: "Document researcher",
  analyst: "Analyst",
  fact_checker: "Fact checker",
  writer: "Writer",
  reviewer: "Reviewer",
};

function minutes(seconds: number) {
  return seconds < 90 ? `${seconds} s` : `${Math.round(seconds / 60)} min`;
}

export function MetricsPanel() {
  const { data, error } = useResource(api.metrics);
  if (error) return null; // the connections panel already explains problems
  if (!data || data.projects === 0) return null;
  return (
    <section className="status metrics">
      <h2>Your research</h2>
      <dl>
        <div>
          <dt>Questions</dt>
          <dd>
            {data.projects}, {data.reports} with a report
            {data.running > 0 && `, ${data.running} running`}
          </dd>
        </div>
        {data.success_rate !== null && (
          <div>
            <dt>Runs that produced a report</dt>
            <dd>{Math.round(data.success_rate * 100)}%</dd>
          </div>
        )}
        {data.avg_run_seconds !== null && (
          <div>
            <dt>Average run</dt>
            <dd>{minutes(data.avg_run_seconds)}</dd>
          </div>
        )}
        {data.avg_rating !== null && (
          <div>
            <dt>Your report ratings</dt>
            <dd>
              {data.avg_rating} of 5, from {data.ratings} {data.ratings === 1 ? "rating" : "ratings"}
            </dd>
          </div>
        )}
        <div>
          <dt>Language model tokens</dt>
          <dd>
            {data.tokens.toLocaleString()}
            {data.tokens_per_task !== null &&
              `, about ${data.tokens_per_task.toLocaleString()} per research task`}
          </dd>
        </div>
      </dl>
      {data.agents.length > 0 && (
        <details>
          <summary>By agent</summary>
          <table>
            <thead>
              <tr>
                <th scope="col">Agent</th>
                <th scope="col">Steps</th>
                <th scope="col">Failed</th>
                <th scope="col">Avg time</th>
                <th scope="col">Retries</th>
              </tr>
            </thead>
            <tbody>
              {data.agents.map((a) => (
                <tr key={a.agent}>
                  <th scope="row">{AGENT[a.agent] ?? a.agent}</th>
                  <td>{a.runs}</td>
                  <td>{a.failed}</td>
                  <td>{a.avg_seconds !== null ? `${a.avg_seconds} s` : ""}</td>
                  <td>{a.retries}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">Counts the latest run of each question.</p>
        </details>
      )}
    </section>
  );
}
