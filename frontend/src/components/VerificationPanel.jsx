import DataTable from "./DataTable.jsx";

const LOOK = {
  match: { label: "Both methods agree", box: "border-brand bg-brand-tint/40", badge: "bg-brand-tint text-brand-dark" },
  differs: { label: "The two methods disagree", box: "border-danger bg-danger-tint/50", badge: "bg-danger-tint text-danger" },
  inconclusive: { label: "Couldn't compare completely", box: "border-warn bg-warn-tint/50", badge: "bg-warn-tint text-warn" },
  failed: { label: "Check could not be completed", box: "border-warn bg-warn-tint/50", badge: "bg-warn-tint text-warn" },
};

// The result of "Verify this answer": the answer was worked out a second way and compared.
export default function VerificationPanel({ verification }) {
  const look = LOOK[verification.status] || LOOK.failed;
  return (
    <div className={"flex flex-col gap-2 rounded-lg border px-4 py-3 " + look.box}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={"rounded px-2 py-0.5 text-xs font-semibold " + look.badge}>{look.label}</span>
      </div>
      <p>{verification.summary}</p>

      {verification.status === "differs" && (
        <p className="text-sm">
          Don't rely on this answer yet. Compare the two queries below, or ask the question a different way.
        </p>
      )}
      {verification.details?.length > 0 && (
        <ul className="list-disc pl-5 text-sm text-muted">
          {verification.details.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      )}

      {verification.sql && (
        <details className="rounded-md border border-line bg-white">
          <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Show the second query and its result</summary>
          <pre className="overflow-x-auto border-t border-line bg-mist px-3 py-2 text-sm">{verification.sql}</pre>
          {verification.rows.length > 0 && (
            <div className="border-t border-line p-2">
              <DataTable columns={verification.columns} rows={verification.rows} className="max-h-60" />
            </div>
          )}
        </details>
      )}
      {verification.note && <p className="text-xs text-muted">{verification.note}</p>}
    </div>
  );
}
