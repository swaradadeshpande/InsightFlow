import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client.js";
import AskPanel from "../components/AskPanel.jsx";
import DataTable from "../components/DataTable.jsx";
import HealthPanel from "../components/HealthPanel.jsx";
import ProfileSummary from "../components/ProfileSummary.jsx";

function Stat({ label, value }) {
  return (
    <div className="rounded-lg border border-line bg-white px-4 py-3">
      <p className="text-sm text-muted">{label}</p>
      <p className="num text-xl font-bold">{value}</p>
    </div>
  );
}

export default function DatasetPreviewPage() {
  const { id } = useParams();
  const [dataset, setDataset] = useState(null);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setDataset(null);
    setPreview(null);
    setError("");
    Promise.all([api.getDataset(id), api.previewDataset(id, 50)])
      .then(([d, p]) => {
        setDataset(d);
        setPreview(p);
      })
      .catch((err) => setError(err.message));
  }, [id]);

  if (error) {
    return (
      <div className="flex flex-col gap-4">
        <p role="alert" className="rounded-md bg-danger-tint px-3 py-2 text-danger">
          {error}
        </p>
        <Link to="/" className="font-semibold text-brand underline">
          Back to your files
        </Link>
      </div>
    );
  }
  if (!dataset || !preview) return <p className="text-muted">Loading…</p>;

  const { profile } = dataset;
  return (
    <div className="flex flex-col gap-8">
      <div>
        <Link to="/" className="text-sm font-semibold text-brand underline">
          Back to your files
        </Link>
        <h1 className="mt-2 break-words text-2xl font-bold">{dataset.original_filename}</h1>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Rows" value={dataset.row_count.toLocaleString()} />
        <Stat label="Columns" value={dataset.column_count} />
        <Stat label="Uploaded as" value={dataset.file_type.toUpperCase()} />
        <Stat label="Sample rows kept" value={profile.sample_rows.length} />
      </div>

      <HealthPanel datasetId={id} />

      <AskPanel key={id} datasetId={id} />

      <section>
        <h2 className="mb-3 text-xl font-bold">Columns</h2>
        <ProfileSummary profile={profile} />
      </section>

      <section>
        <h2 className="mb-1 text-xl font-bold">First rows</h2>
        <p className="mb-3 text-sm text-muted">
          Showing {preview.shown_rows} of {preview.total_rows.toLocaleString()} rows.
        </p>
        <DataTable columns={preview.columns} rows={preview.rows} />
      </section>

      <p className="rounded-md border border-line bg-white px-4 py-3 text-sm text-muted">
        Not built yet: fixing data problems for you (the health check only suggests fixes) and saving a chat as a report.
      </p>
    </div>
  );
}
