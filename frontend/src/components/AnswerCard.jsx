import Chart from "./Chart.jsx";
import DataTable from "./DataTable.jsx";
import VerificationPanel from "./VerificationPanel.jsx";

function Badge({ tone, children }) {
  const tones = { good: "bg-brand-tint text-brand-dark", warn: "bg-warn-tint text-warn" };
  return <span className={"rounded px-2 py-0.5 text-xs font-semibold " + tones[tone]}>{children}</span>;
}

// Live status while the question is being answered in the background
function Progress({ events }) {
  if (events.length === 0) return <p className="text-muted">Starting…</p>;
  return (
    <ol aria-live="polite" className="flex flex-col gap-1 text-sm">
      {events.map((event, i) => {
        const current = i === events.length - 1;
        return (
          <li key={i} className={current ? "font-semibold text-ink" : "text-muted"}>
            {current ? "Now: " : "Done: "}
            {event.message}
          </li>
        );
      })}
    </ol>
  );
}

// `exchange` is one question from the API (+ `progress`, which only lives in the browser)
export default function AnswerCard({ exchange, busy, onRetry, onVerify }) {
  const running = exchange.status === "running";
  const verifying = exchange.verification?.status === "running";
  const canVerify = exchange.status === "answered" && exchange.grounded && Boolean(exchange.sql);
  const hasTable = exchange.columns.length > 0;

  return (
    <article className="rounded-lg border border-line bg-white">
      <header className="border-b border-line px-4 py-3">
        <p className="font-semibold">{exchange.question}</p>
      </header>

      <div className="flex flex-col gap-4 px-4 py-4">
        {running && <Progress events={exchange.progress || []} />}

        {exchange.error && (
          <div className="flex flex-col items-start gap-3">
            <p role="alert" className="rounded-md bg-danger-tint px-3 py-2 text-sm text-danger">
              {exchange.error}
            </p>
            <button type="button" onClick={onRetry} disabled={busy} className="btn-quiet">
              Ask again
            </button>
          </div>
        )}

        {!running && !exchange.error && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {exchange.status === "failed" && <Badge tone="warn">Could not finish</Badge>}
              {exchange.status === "answered" && exchange.grounded && <Badge tone="good">Based on a query that ran</Badge>}
              {exchange.status === "answered" && !exchange.grounded && <Badge tone="warn">No calculation was run</Badge>}
            </div>

            <p className={exchange.status === "failed" ? "text-warn" : ""}>{exchange.answer}</p>

            {exchange.chart && <Chart chart={exchange.chart} />}

            {exchange.sql && (
              <details className="rounded-md border border-line">
                <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Show the SQL used</summary>
                <pre className="overflow-x-auto border-t border-line bg-mist px-3 py-2 text-sm">{exchange.sql}</pre>
              </details>
            )}

            {hasTable && (
              <div>
                <p className="mb-1 text-sm text-muted">
                  {exchange.rows.length === 0
                    ? "The query returned no rows."
                    : `Result: ${exchange.rows.length.toLocaleString()} row${exchange.rows.length === 1 ? "" : "s"}` +
                      (exchange.truncated ? " (there were more, only the first rows are kept)" : "")}
                </p>
                {exchange.rows.length > 0 && <DataTable columns={exchange.columns} rows={exchange.rows} className="max-h-80" />}
              </div>
            )}

            {canVerify && !verifying && (
              <div className="flex flex-wrap items-center gap-3">
                <button type="button" onClick={onVerify} disabled={busy} className="btn-quiet">
                  {exchange.verification ? "Verify again" : "Verify this answer"}
                </button>
                {!exchange.verification && (
                  <span className="text-sm text-muted">Works the answer out a second way and compares the two results.</span>
                )}
              </div>
            )}
            {verifying && <Progress events={exchange.progress || []} />}
            {exchange.verification && !verifying && <VerificationPanel verification={exchange.verification} />}

            {exchange.steps.length > 0 && (
              <details className="text-sm">
                <summary className="cursor-pointer font-semibold">How it got there</summary>
                <ol className="mt-2 flex list-decimal flex-col gap-2 pl-5 text-muted">
                  {exchange.steps.map((step, i) => (
                    <li key={i}>
                      <span className={step.type === "retry" || step.type === "chart" ? "text-warn" : ""}>{step.detail}</span>
                      {step.sql && <pre className="mt-1 overflow-x-auto rounded bg-mist px-2 py-1 text-xs text-ink">{step.sql}</pre>}
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </>
        )}
      </div>
    </article>
  );
}
