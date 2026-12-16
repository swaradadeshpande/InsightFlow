"""Describe a dataset: columns, types, null counts, basic stats and a few sample rows.

This summary is what the AI assistant will be given in Phase 2 instead of the raw
data, so it must stay small and JSON-friendly.
"""
import math
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

SAMPLE_ROW_COUNT = 5
TOP_VALUES = 3
# Only ISO-style dates (2024-03-15, 2024-03-15 10:30:00) are detected in Phase 1.
# Formats like 03/04/2024 are ambiguous (day-first or month-first?) so they stay "text".
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?")


class ProfilingError(Exception):
    pass


def to_py(value: Any) -> Any:
    """Convert numpy/pandas scalars into plain JSON-safe Python values."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return None if (math.isnan(value) or math.isinf(value)) else value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bool, int, str)):
        return value
    return str(value)


def profile_csv(path: Path) -> dict[str, Any]:
    try:
        frame = pd.read_csv(path, low_memory=False)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise ProfilingError("Could not read this file as a table.") from exc

    if len(frame) == 0:
        raise ProfilingError("The file has column headers but no data rows.")

    frame.columns = [str(c) for c in frame.columns]
    columns = [_profile_column(frame[name], name, len(frame)) for name in frame.columns]
    sample = frame.head(SAMPLE_ROW_COUNT)
    sample_rows = [
        {name: to_py(row[name]) for name in frame.columns} for _, row in sample.iterrows()
    ]

    return {
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "columns": columns,
        "sample_rows": sample_rows,
    }


def _profile_column(series: pd.Series, name: str, total_rows: int) -> dict[str, Any]:
    non_null = series.dropna()
    null_count = int(series.isna().sum())
    kind = _infer_type(series, non_null)

    info: dict[str, Any] = {
        "name": name,
        "type": kind,
        "null_count": null_count,
        "null_percent": round(100 * null_count / total_rows, 2),
        "unique_count": int(non_null.nunique()),
        "stats": {},
    }

    if kind in ("integer", "float"):
        info["stats"] = {
            "min": to_py(non_null.min()),
            "max": to_py(non_null.max()),
            "mean": _rounded(non_null.mean()),
            "median": _rounded(non_null.median()),
            "std": _rounded(non_null.std()) if len(non_null) > 1 else None,
        }
    elif kind == "datetime":
        parsed = pd.to_datetime(non_null, errors="coerce", format="mixed")
        info["stats"] = {"min": to_py(parsed.min()), "max": to_py(parsed.max())}
    elif kind in ("text", "boolean"):
        top = non_null.value_counts().head(TOP_VALUES)
        info["stats"] = {
            "top_values": [{"value": to_py(v), "count": int(c)} for v, c in top.items()]
        }
    return info


def _infer_type(series: pd.Series, non_null: pd.Series) -> str:
    if len(non_null) == 0:
        return "empty"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_integer_dtype(series):
        return "integer"
    if pd.api.types.is_float_dtype(series):
        # pandas turns an integer column with blanks into floats (1, 2, NaN -> 1.0, 2.0, NaN).
        # If every real value is a whole number, call it an integer: that is what
        # the column means, and what DuckDB will infer in later phases.
        if (non_null % 1 == 0).all():
            return "integer"
        return "float"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    # Text column: check whether it holds ISO dates
    sample = non_null.astype(str).head(200)
    if sample.map(lambda v: bool(_ISO_DATE.match(v))).mean() >= 0.9:
        return "datetime"
    return "text"


def _rounded(value: Any) -> float | None:
    cleaned = to_py(value)
    return None if cleaned is None else round(float(cleaned), 4)
