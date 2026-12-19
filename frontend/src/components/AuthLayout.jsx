import { Link } from "react-router-dom";

// A small decorative spreadsheet: one highlighted cell, one example question.
// It is an illustration only: nothing on it is real data and it isn't interactive.
const HEAD = ["", "A", "B", "C", "D"];
const ROWS = [
  ["1", "Region", "Q1", "Q2", "Q3"],
  ["2", "North", "120", "134", "151"],
  ["3", "South", "98", "97", "118"],
  ["4", "East", "75", "112", "109"],
  ["5", "West", "142", "138", "140"],
];

function SpreadsheetIllustration() {
  return (
    <div aria-hidden="true" className="w-full max-w-md">
      <p className="mb-2 rounded-md border border-line bg-white px-3 py-2 text-sm text-muted">
        Example question: <span className="text-ink">Which region grew the most since Q1?</span>
      </p>
      <table className="num w-full border-collapse overflow-hidden rounded-md bg-white text-sm">
        <thead>
          <tr>
            {HEAD.map((h, i) => (
              <th key={i} className="border border-line bg-mist px-3 py-1.5 text-center font-normal text-muted">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ROWS.map((row, r) => (
            <tr key={r}>
              {row.map((cell, c) => {
                const isHighlight = r === 3 && c === 4;
                const isHeader = c === 0;
                return (
                  <td
                    key={c}
                    className={
                      "border border-line px-3 py-1.5 " +
                      (isHeader ? "bg-mist text-center text-muted " : "") +
                      (isHighlight ? "bg-brand-tint font-semibold text-brand-dark outline outline-2 -outline-offset-2 outline-brand" : "")
                    }
                  >
                    {cell}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AuthLayout({ title, subtitle, children, footer }) {
  return (
    <div className="grid min-h-screen md:grid-cols-2">
      <section className="hidden flex-col justify-between bg-brand-tint/60 p-10 md:flex">
        <Link to="/login" className="font-display text-2xl font-bold text-brand">
          InsightFlow
        </Link>
        <div className="flex flex-col gap-6">
          <h2 className="max-w-sm text-3xl font-bold leading-tight">
            Ask your spreadsheet a question and see how the answer was worked out.
          </h2>
          <SpreadsheetIllustration />
        </div>
        <p className="text-sm text-muted">Work in progress: upload, data checks, AI questions, charts and answer checking work today.</p>
      </section>

      <section className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <Link to="/login" className="mb-8 block font-display text-xl font-bold text-brand md:hidden">
            InsightFlow
          </Link>
          <h1 className="text-2xl font-bold">{title}</h1>
          <p className="mb-6 mt-1 text-muted">{subtitle}</p>
          {children}
          <p className="mt-6 text-sm text-muted">{footer}</p>
        </div>
      </section>
    </div>
  );
}
