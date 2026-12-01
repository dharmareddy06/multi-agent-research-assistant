import type { Claim, Evidence, TaskEvidence } from "@/types/api";

const STATUS: Record<string, string> = {
  verified: "Verified",
  partially_supported: "Partly supported",
  contradicted: "Sources disagree",
  unsupported: "Unsupported",
  needs_revision: "Needs revision",
  unchecked: "Not checked",
};
const KIND = { fact: "", opinion: "Opinion", prediction: "Prediction" };
const STANCE = { supports: "Supports", contradicts: "Contradicts", context: "Context" };

function Passage({ e }: { e: Evidence }) {
  const safe = e.url && /^https?:\/\//i.test(e.url);
  return (
    <li className={`stance-${e.stance}`}>
      <blockquote>{e.passage}</blockquote>
      <p className="muted">
        {STANCE[e.stance]}.{" "}
        {safe ? (
          <a className="plain" href={e.url!} target="_blank" rel="noopener noreferrer">
            {e.source_title}
          </a>
        ) : (
          e.source_title
        )}
        , {e.publisher}
        {e.page_number !== null && `, page ${e.page_number}`}
      </p>
    </li>
  );
}

function ClaimItem({ claim }: { claim: Claim }) {
  return (
    <li>
      <div className="task">
        <p>
          {KIND[claim.kind] && <strong>{KIND[claim.kind]}: </strong>}
          {claim.statement}
        </p>
        <span className={`state claim-${claim.verification_status}`}>
          {STATUS[claim.verification_status] ?? claim.verification_status}
        </span>
      </div>
      {claim.issues.map((issue) => (
        <p className="muted" key={issue}>
          {issue}
        </p>
      ))}
      {claim.evidence.length > 0 && (
        <details>
          <summary>
            {claim.evidence.length} {claim.evidence.length === 1 ? "passage" : "passages"}
          </summary>
          <ul className="passages">
            {claim.evidence.map((e) => (
              <Passage key={e.id} e={e} />
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}

function Notes({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <details>
      <summary>
        {title} ({items.length})
      </summary>
      <ul className="failed">
        {items.map((i) => (
          <li key={i}>{i}</li>
        ))}
      </ul>
    </details>
  );
}

export function EvidencePanel({ data }: { data: TaskEvidence[] }) {
  if (!data.length) return null;
  const claims = data.flatMap((t) => t.claims);
  const good = claims.filter((c) => c.verification_status === "verified").length;
  return (
    <section className="evidence">
      <h2>
        Claims ({good} of {claims.length} verified)
      </h2>
      <p className="muted">
        Verified means two independent sources support the claim. A passage is always copied from a
        saved source.
      </p>
      {data.map((t) => (
        <div key={t.task_id} className="topic">
          <h3>
            {t.task_name}
            {t.round > 0 && ` (follow-up ${t.round})`}
          </h3>
          {t.claims.length ? (
            <ul>
              {t.claims.map((c) => (
                <ClaimItem key={c.id} claim={c} />
              ))}
            </ul>
          ) : (
            <p className="muted">No claim could be drawn from the sources.</p>
          )}
          <Notes title="Contradictions noted by the analyst" items={t.contradictions} />
          <Notes title="Missing information" items={t.gaps} />
        </div>
      ))}
    </section>
  );
}
