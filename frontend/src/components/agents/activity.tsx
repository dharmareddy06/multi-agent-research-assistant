import type { Activity as Data, AgentRun, CollectionOutput, Task } from "@/types/api";

const LABEL: Record<string, string> = {
  pending: "Waiting",
  running: "Running",
  completed: "Done",
  failed: "Failed",
  skipped: "Skipped",
  cancelled: "Cancelled",
};

function count(n: number, noun: string) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

function seconds(run?: AgentRun) {
  return run?.execution_time != null ? `${run.execution_time.toFixed(1)} s` : "";
}

function Status({ value }: { value: string }) {
  return <span className={`state state-${value}`}>{LABEL[value] ?? value}</span>;
}

function Outcome({ task, run }: { task: Task; run?: AgentRun }) {
  if (task.error) return <p className="alert">{task.error}</p>;
  if (task.status !== "completed") return null;
  const out = run?.output as CollectionOutput | undefined;
  return (
    <>
      <p className={task.sources ? "muted" : "alert"}>
        {count(task.sources, "source")}
        {out && `, ${out.saved} new, from ${count(out.found, "search result")}`}. {seconds(run)}
      </p>
      {out?.warnings.map((w) => (
        <p className="muted" key={w}>
          {w}
        </p>
      ))}
      {out && out.failed.length > 0 && (
        <details>
          <summary>{count(out.failed.length, "page")} not saved</summary>
          <ul className="failed">
            {out.failed.map((f) => (
              <li key={f.url}>
                {f.url}: {f.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

export function Activity({ data }: { data: Data }) {
  const planner = data.runs.find((r) => r.agent_name === "planner");
  if (!planner) return null;
  const tokens = data.runs.reduce((n, r) => n + r.tokens_used, 0);
  return (
    <section className="activity">
      <h2>
        Research tasks
        {data.tasks_total !== null && ` (${data.tasks_completed} of ${data.tasks_total} finished)`}
      </h2>
      <ol>
        <li>
          <div className="task">
            <h3>Plan the research</h3>
            <Status value={planner.status} />
          </div>
          {planner.error ? (
            <p className="alert">{planner.error}</p>
          ) : planner.status === "completed" ? (
            <p className="muted">
              {data.tasks_total !== null && `${count(data.tasks_total, "task")}. `}
              {count(tokens, "token")}. {seconds(planner)}
            </p>
          ) : null}
        </li>
        {data.tasks.map((t) => (
          <li key={t.id}>
            <div className="task">
              <h3>{t.task_name}</h3>
              <Status value={t.status} />
            </div>
            <p>{t.question}</p>
            <p className="muted">Searching for: {t.search_query}</p>
            <Outcome task={t} run={data.runs.find((r) => r.task_id === t.id)} />
          </li>
        ))}
      </ol>
    </section>
  );
}
