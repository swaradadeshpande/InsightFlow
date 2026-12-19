import { useEffect, useState } from "react";
import { api } from "../api/client.js";

const SEVERITY = {
  high: { label: "High priority", style: "bg-danger-tint text-danger" },
  medium: { label: "Medium priority", style: "bg-warn-tint text-warn" },
  low: { label: "Low priority", style: "bg-mist text-muted" },
};
const SHOWN_AT_FIRST = 6;

function IssueCard({ issue }) {
  const severity = SEVERITY[issue.severity];
  return (
    <li className="rounded-lg border border-line bg-white px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className={"rounded px-2 py-0.5 text-xs font-semibold " + severity.style}>{severity.label}</span>
        <h3 className="text-base font-semibold">{issue.title}</h3>
      </div>
      <p className="mt-2 text-sm">{issue.detail}</p>
      <p className="mt-2 text-sm text-muted">
        <span className="font-semibold text-ink">Suggested fix: </span>
        {issue.suggestion}
      </p>
      {issue.examples.length > 0 && issue.type !== "duplicate_rows" && (
        <p className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
          Examples:
          {issue.examples.slice(0, 4).map((example, i) => (
            <code key={i} className="rounded bg-mist px-1.5 py-0.5 text-ink">
              {example}
            </code>
          ))}
        </p>
      )}
    </li>
  );
}

export default function HealthPanel({ datasetId }) {
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    setReport(null);
    setError("");
    api.getHealth(datasetId).then(setReport).catch((err) => setError(err.message));
  }, [datasetId]);

  if (error) {
    return (
      <section>
        <h2 className="mb-2 text-xl font-bold">Data health</h2>
        <p role="alert" className="rounded-md bg-danger-tint px-3 py-2 text-sm text-danger">{error}</p>
      </section>
    );
  }
  if (!report) return <p className="text-muted">Checking your data…</p>;

  if (report.status === "unavailable") {
    return (
      <section>
        <h2 className="mb-2 text-xl font-bold">Data health</h2>
        <p className="rounded-md border border-line bg-white px-4 py-3 text-sm text-muted">
          {report.message || "The health check could not run for this file."} Your file was uploaded fine; it just wasn't checked.
        </p>
      </section>
    );
  }

  const { summary, issues } = report;
  const shown = showAll ? issues : issues.slice(0, SHOWN_AT_FIRST);
  const headline =
    summary.total === 0
      ? "No problems found by the checks we ran."
      : `${summary.total} thing${summary.total === 1 ? "" : "s"} worth a look` +
        ` (${[summary.high && `${summary.high} high`, summary.medium && `${summary.medium} medium`, summary.low && `${summary.low} low`]
          .filter(Boolean)
          .join(", ")}).`;

  return (
    <section>
      <h2 className="text-xl font-bold">Data health</h2>
      <p className="mb-3 mt-1 text-sm text-muted">
        {headline} Checked {report.rows_checked.toLocaleString()} rows. These are suggestions only: nothing in your data was changed.
      </p>

      {issues.length > 0 && (
        <>
          <ul className="flex flex-col gap-3">
            {shown.map((issue) => (
              <IssueCard key={issue.id} issue={issue} />
            ))}
          </ul>
          {issues.length > SHOWN_AT_FIRST && (
            <button type="button" className="btn-quiet mt-3" onClick={() => setShowAll((v) => !v)}>
              {showAll ? "Show fewer" : `Show all ${issues.length}`}
            </button>
          )}
        </>
      )}

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer font-semibold">What was checked, and the limits</summary>
        <div className="mt-2 flex flex-col gap-2 text-muted">
          <p>Checked for: {report.checked.join("; ")}.</p>
          <ul className="list-disc pl-5">
            {report.notes.map((note, i) => (
              <li key={i}>{note}</li>
            ))}
            {report.skipped.map((note, i) => (
              <li key={`s${i}`} className="text-warn">{note}</li>
            ))}
          </ul>
          <p>The AI assistant is told about the duplicate, placeholder, mixed-type and spelling problems, so it can work around them.</p>
        </div>
      </details>
    </section>
  );
}
