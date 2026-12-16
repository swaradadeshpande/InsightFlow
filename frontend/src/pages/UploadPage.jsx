import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client.js";

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function UploadPage() {
  const [datasets, setDatasets] = useState(null);
  const [listError, setListError] = useState("");
  const [uploadError, setUploadError] = useState("");
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef(null);

  const refresh = useCallback(() => {
    api
      .listDatasets()
      .then(setDatasets)
      .catch((err) => setListError(err.message));
  }, []);

  useEffect(refresh, [refresh]);

  async function uploadFile(file) {
    if (!file) return;
    setUploadError("");
    setUploading(true);
    try {
      await api.uploadDataset(file);
      refresh();
    } catch (err) {
      setUploadError(err.message);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function handleDelete(dataset) {
    if (!window.confirm(`Delete "${dataset.original_filename}"? This can't be undone.`)) return;
    try {
      await api.deleteDataset(dataset.id);
      refresh();
    } catch (err) {
      setListError(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-10">
      <section>
        <h1 className="text-2xl font-bold">Your data</h1>
        <p className="mb-4 mt-1 max-w-prose text-muted">
          Upload a CSV or Excel file to see what's inside it. At this stage InsightFlow reads and describes your
          file; asking questions and drawing charts come in the next phases.
        </p>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            uploadFile(e.dataTransfer.files[0]);
          }}
          className={
            "flex flex-col items-center gap-3 rounded-lg border-2 border-dashed px-6 py-10 text-center " +
            (dragging ? "border-brand bg-brand-tint" : "border-line bg-white")
          }
        >
          <p className="font-semibold">{uploading ? "Reading your file…" : "Drop a file here"}</p>
          <p className="text-sm text-muted">.csv or .xlsx. For Excel workbooks, only the first sheet is read.</p>
          <input
            ref={inputRef}
            id="file-input"
            type="file"
            accept=".csv,.xlsx"
            className="sr-only"
            disabled={uploading}
            onChange={(e) => uploadFile(e.target.files[0])}
          />
          <label htmlFor="file-input" className={"btn-primary cursor-pointer " + (uploading ? "opacity-60" : "")}>
            Choose a file
          </label>
        </div>
        {uploadError && (
          <p role="alert" className="mt-3 rounded-md bg-danger-tint px-3 py-2 text-sm text-danger">
            {uploadError}
          </p>
        )}
      </section>

      <section>
        <h2 className="mb-3 text-xl font-bold">Uploaded files</h2>
        {listError && (
          <p role="alert" className="mb-3 rounded-md bg-danger-tint px-3 py-2 text-sm text-danger">
            {listError}
          </p>
        )}
        {datasets === null && !listError && <p className="text-muted">Loading…</p>}
        {datasets?.length === 0 && <p className="text-muted">Nothing uploaded yet. Your files will show up here.</p>}
        {datasets?.length > 0 && (
          <div className="overflow-x-auto rounded-lg border border-line bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-mist">
                <tr>
                  <th className="px-3 py-2 font-semibold">File</th>
                  <th className="px-3 py-2 font-semibold">Rows</th>
                  <th className="px-3 py-2 font-semibold">Columns</th>
                  <th className="px-3 py-2 font-semibold">Size</th>
                  <th className="px-3 py-2 font-semibold">Uploaded</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {datasets.map((d) => (
                  <tr key={d.id} className="border-t border-line">
                    <td className="px-3 py-2">
                      <Link to={`/datasets/${d.id}`} className="font-semibold text-brand underline">
                        {d.original_filename}
                      </Link>
                    </td>
                    <td className="num px-3 py-2">{d.row_count.toLocaleString()}</td>
                    <td className="num px-3 py-2">{d.column_count}</td>
                    <td className="num px-3 py-2">{formatSize(d.size_bytes)}</td>
                    <td className="whitespace-nowrap px-3 py-2">{new Date(d.created_at).toLocaleString()}</td>
                    <td className="px-3 py-2 text-right">
                      <button onClick={() => handleDelete(d)} className="text-danger underline">
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
