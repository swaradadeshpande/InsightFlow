// One row per column: type, how many blanks, how many distinct values, and a short stats line.
function describeStats(column) {
  const s = column.stats || {};
  if (column.type === "integer" || column.type === "float") {
    return `min ${s.min}, max ${s.max}, mean ${s.mean}`;
  }
  if (column.type === "datetime") return `from ${s.min} to ${s.max}`;
  if (s.top_values?.length) {
    return "most common: " + s.top_values.map((t) => `${t.value} (${t.count})`).join(", ");
  }
  return column.type === "empty" ? "no values" : "";
}

export default function ProfileSummary({ profile }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-white">
      <table className="min-w-full text-left text-sm">
        <thead className="bg-mist">
          <tr>
            <th className="px-3 py-2 font-semibold">Column</th>
            <th className="px-3 py-2 font-semibold">Type</th>
            <th className="px-3 py-2 font-semibold">Blank cells</th>
            <th className="px-3 py-2 font-semibold">Distinct values</th>
            <th className="px-3 py-2 font-semibold">Summary</th>
          </tr>
        </thead>
        <tbody>
          {profile.columns.map((c) => (
            <tr key={c.name} className="border-t border-line align-top">
              <td className="whitespace-nowrap px-3 py-2 font-semibold">{c.name}</td>
              <td className="px-3 py-2">
                <span className="rounded bg-brand-tint px-2 py-0.5 text-brand-dark">{c.type}</span>
              </td>
              <td className="num whitespace-nowrap px-3 py-2">
                {c.null_count} ({c.null_percent}%)
              </td>
              <td className="num px-3 py-2">{c.unique_count}</td>
              <td className="num px-3 py-2 text-muted">{describeStats(c)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
