"""Safe handling of uploaded files.

What happens to every upload:
  1. The extension is checked (.csv or .xlsx only).
  2. The bytes are streamed to a temporary file while counting size, so a huge
     upload is rejected without loading it into memory.
  3. The content is converted into one canonical format: a UTF-8, comma-separated
     CSV saved under a random generated name. The user's filename is never used
     as a path. Later phases (DuckDB queries) only ever have to deal with this
     one format.
"""
import csv
import io
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from fastapi import UploadFile

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
_CHUNK_SIZE = 1024 * 1024  # 1 MB


class UploadError(Exception):
    """A problem with the uploaded file that the user should be told about."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class StoredUpload:
    original_filename: str
    stored_filename: str  # generated, e.g. "3f2a...c1.csv"
    file_type: str  # "csv" or "xlsx"
    size_bytes: int  # size of what the user uploaded


def clean_display_name(filename: str | None) -> str:
    """Make a filename safe to show in the UI (not to use as a path)."""
    name = os.path.basename((filename or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:255] or "upload"


def save_upload(upload: UploadFile, upload_dir: Path, max_bytes: int) -> StoredUpload:
    display_name = clean_display_name(upload.filename)
    extension = Path(display_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise UploadError("Only .csv and .xlsx files are supported.")

    upload_dir.mkdir(parents=True, exist_ok=True)
    raw_path = upload_dir / f"{uuid.uuid4().hex}.upload.tmp"
    final_path = upload_dir / f"{uuid.uuid4().hex}.csv"

    try:
        size = _stream_to_disk(upload, raw_path, max_bytes)
        if size == 0:
            raise UploadError("The file is empty.")
        if extension == ".csv":
            _normalise_csv(raw_path, final_path)
        else:
            _convert_xlsx_to_csv(raw_path, final_path)
    except Exception:
        final_path.unlink(missing_ok=True)
        raise
    finally:
        raw_path.unlink(missing_ok=True)

    return StoredUpload(
        original_filename=display_name,
        stored_filename=final_path.name,
        file_type=extension.lstrip("."),
        size_bytes=size,
    )


def _stream_to_disk(upload: UploadFile, destination: Path, max_bytes: int) -> int:
    total = 0
    with open(destination, "wb") as out:
        while chunk := upload.file.read(_CHUNK_SIZE):
            total += len(chunk)
            if total > max_bytes:
                out.close()
                destination.unlink(missing_ok=True)
                limit_mb = max_bytes // (1024 * 1024)
                raise UploadError(f"File is too large. The limit is {limit_mb} MB.", 413)
            out.write(chunk)
    return total


def _decode_text(data: bytes) -> str:
    """Excel often saves CSVs as Windows-1252, not UTF-8, so try both."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")  # never fails; may show odd characters


def _normalise_csv(raw_path: Path, final_path: Path) -> None:
    text = _decode_text(raw_path.read_bytes())
    if not text.strip():
        raise UploadError("The file is empty.")

    try:
        delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","

    # Re-write row by row with the csv module (not pandas) so values stay exactly
    # as typed: "007" stays "007" instead of turning into 7.
    try:
        with open(final_path, "w", encoding="utf-8", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
                writer.writerow(row)
    except csv.Error as exc:
        raise UploadError(f"This doesn't look like a valid CSV file ({exc}).") from exc

    _check_readable(final_path)


def _convert_xlsx_to_csv(raw_path: Path, final_path: Path) -> None:
    try:
        # Only the FIRST sheet is read (see "Known limitations" in the README).
        frame = pd.read_excel(raw_path, sheet_name=0, engine="openpyxl")
    except Exception as exc:
        raise UploadError("Could not read this Excel file. Is it a valid .xlsx?") from exc
    if frame.empty:
        raise UploadError("The first sheet of this workbook has no data rows.")
    frame.to_csv(final_path, index=False, encoding="utf-8")
    _check_readable(final_path)


def _check_readable(csv_path: Path) -> None:
    try:
        frame = pd.read_csv(csv_path, nrows=100)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise UploadError("Could not read any table from this file.") from exc
    if len(frame.columns) == 0:
        raise UploadError("Could not find any columns in this file.")
