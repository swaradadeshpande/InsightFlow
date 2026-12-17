// A plain scrollable table. Used for both the data preview and the column profile.
export default function DataTable({ columns, rows, className = "" }) {
  return (
    <div className={"overflow-auto rounded-lg border border-line bg-white " + className}>
      <table className="min-w-full text-left text-sm">
        <thead className="sticky top-0 bg-mist text-ink">
          <tr>
            {columns.map((name) => (
              <th key={name} className="whitespace-nowrap border-b border-line px-3 py-2 font-semibold">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-b border-line last:border-0">
              {row.map((cell, j) => (
                <td key={j} className="num max-w-xs truncate whitespace-nowrap px-3 py-1.5">
                  {cell === null ? <span className="text-muted/60">empty</span> : String(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
