import DataTable from "./DataTable.jsx";

function Badge({ tone, children }) {
  const tones = {
    good: "bg-brand-tint text-brand-dark",
    warn: "bg-warn-tint text-warn",
  };
  return <span className={"rounded px-2 py-0.5 text-xs font-semibold " + tones[tone]}>{children}</span>;
}

// One question and everything we know about its answer.
// `exchange` is { question, pending?, error?, result? }
export default function AnswerCard({ exchange, busy, onRetry }) {
  const { question, pending, error, result } = exchange;

  return (
    <article className="rounded-lg border border-line bg-white">
      <header className="border-b border-line px-4 py-3">
        <p className="font-semibold">{question}</p>
      </header>

      <div className="flex flex-col gap-4 px-4 py-4">
        {pending && <p className="text-muted">Working on it. Writing and running queries can take 10 to 30 seconds.</p>}

        {error && (
          <div className="flex flex-col items-start gap-3">
            <p role="alert" className="rounded-md bg-danger-tint px-3 py-2 text-sm text-danger">
              {error}
            </p>
            <button type="button" onClick={onRetry} disabled={busy} className="btn-quiet">
              Ask again
            </button>
          </div>
        )}

        {result && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {result.status === "failed" && <Badge tone="warn">Could not finish</Badge>}
              {result.status === "answered" && result.grounded && <Badge tone="good">Based on a query that ran</Badge>}
              {result.status === "answered" && !result.grounded && <Badge tone="warn">No calculation was run</Badge>}
            </div>

            <p className={result.status === "failed" ? "text-warn" : ""}>{result.answer}</p>

            {result.sql && (
              <details className="rounded-md border border-line">
                <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Show the SQL used</summary>
                <pre className="overflow-x-auto border-t border-line bg-mist px-3 py-2 text-sm">{result.sql}</pre>
              </details>
            )}

            {result.columns.length > 0 && (
              <div>
                <p className="mb-1 text-sm text-muted">
                  {result.rows.length === 0
                    ? "The query returned no rows."
                    : `Result: ${result.rows.length.toLocaleString()} row${result.rows.length === 1 ? "" : "s"}` +
                      (result.truncated ? " (there were more, only the first rows are kept)" : "")}
                </p>
                {result.rows.length > 0 && <DataTable columns={result.columns} rows={result.rows} className="max-h-80" />}
              </div>
            )}

            <details className="text-sm">
              <summary className="cursor-pointer font-semibold">How it got there</summary>
              <ol className="mt-2 flex list-decimal flex-col gap-2 pl-5 text-muted">
                {result.steps.map((step, i) => (
                  <li key={i}>
                    <span className={step.type === "retry" ? "text-warn" : ""}>{step.detail}</span>
                    {step.sql && <pre className="mt-1 overflow-x-auto rounded bg-mist px-2 py-1 text-xs text-ink">{step.sql}</pre>}
                  </li>
                ))}
              </ol>
            </details>
          </>
        )}
      </div>
    </article>
  );
}
