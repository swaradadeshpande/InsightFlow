"""Automatic data health check.

Runs on upload (and lazily for older datasets) and looks for the problems that most often make
analysis answers wrong:
  - exact duplicate rows
  - blank values
  - placeholder text pretending to be data ("N/A", "-", "unknown")
  - columns that mix numbers (or dates) with text
  - unusual numeric values (outliers)
  - the same category written several ways ("North", "north ", "NORTH")
  - columns that never change

Everything is computed by DuckDB on the same table the AI queries, so what is reported here is
exactly what the SQL will see. Every finding comes with a plain-English suggested fix. These are
SUGGESTIONS only: nothing is changed in your data.

Honest limits are written into the report itself ("notes" and "skipped"), for example that outliers
use a wide rule and that only the first 60 columns are checked.
"""
import logging
import math
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.query_engine import QueryEngine, QueryError
from app.services.schema_context import column_kind, looks_like_id, quote_identifier

logger = logging.getLogger(__name__)
REPORT_VERSION = 1
MAX_COLUMNS_CHECKED = 60
CATEGORICAL_LIMIT = 200  # only look for inconsistent spelling in columns with at most this many distinct values
MAX_CATEGORICAL_COLUMNS = 25
MAX_OUTLIER_EXAMPLE_COLUMNS = 15
OUTLIER_IQR_MULTIPLIER = 3.0
MIN_ROWS_FOR_OUTLIERS = 10
PLACEHOLDERS = ("n/a", "na", "null", "none", "nan", "nil", "-", "--", "?", "unknown", "missing", "tbd", "not available")
_PLACEHOLDER_SQL = ", ".join("'" + p.replace("'", "''") + "'" for p in PLACEHOLDERS)
_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

CHECKED = [
    "exact duplicate rows",
    "blank values",
    "placeholder text such as N/A or unknown",
    "columns that mix numbers or dates with text",
    "unusual numeric values",
    "the same category written in different ways",
    "columns with a single value",
]
NOTES = [
    "Unusual values use a wide rule (beyond 3 times the interquartile range) and are always shown as low priority: skewed data often has legitimate big values.",
    "Duplicates are rows that are identical in every column. Repeated IDs with different details are not flagged.",
    "These are suggestions only. Nothing in your data has been changed.",
]


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _num(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.2f}".rstrip("0").rstrip(".")


def _issue(kind: str, severity: str, column: str | None, title: str, detail: str, suggestion: str,
           examples: list | None = None, ai_note: str | None = None) -> dict[str, Any]:
    return {
        "id": f"{kind}:{column}" if column is not None else kind,
        "type": kind,
        "severity": severity,
        "column": column,
        "title": title,
        "detail": detail,
        "suggestion": suggestion,
        "examples": examples or [],
        "ai_note": ai_note,  # a one-line hint for the AI; not shown to the user
    }


def unavailable_report(message: str) -> dict[str, Any]:
    return {
        "version": REPORT_VERSION, "status": "unavailable", "message": message, "rows_checked": 0,
        "summary": {"high": 0, "medium": 0, "low": 0, "total": 0},
        "issues": [], "checked": [], "notes": [], "skipped": [],
    }


# ---------------------------------------------------------------------------------------
def run_health_check(engine: QueryEngine) -> dict[str, Any]:
    schema = engine.schema()
    total = engine.run("SELECT COUNT(*) FROM data").rows[0][0]
    issues: list[dict[str, Any]] = []
    skipped: list[str] = []
    columns = schema[:MAX_COLUMNS_CHECKED]
    if len(schema) > MAX_COLUMNS_CHECKED:
        skipped.append(f"Only the first {MAX_COLUMNS_CHECKED} of {len(schema)} columns were checked.")

    if total == 0:
        return {**unavailable_report("The table has no rows."), "status": "clean"}

    _check_duplicates(engine, total, issues, skipped)
    stats = _column_stats(engine, columns, skipped)
    _check_columns(engine, columns, stats, total, issues, skipped)
    _check_outliers(engine, columns, stats, total, issues, skipped)
    _check_inconsistent_text(engine, columns, stats, issues, skipped)

    order = {name: i for i, (name, _) in enumerate(schema)}
    issues.sort(key=lambda i: (_SEVERITY_ORDER[i["severity"]], order.get(i["column"], -1), i["type"]))
    summary = {s: sum(1 for i in issues if i["severity"] == s) for s in _SEVERITY_ORDER}
    summary["total"] = len(issues)
    status = "clean" if not issues else ("attention" if summary["high"] or summary["medium"] else "minor")
    return {
        "version": REPORT_VERSION, "status": status, "rows_checked": total, "summary": summary,
        "issues": issues, "checked": CHECKED, "notes": NOTES, "skipped": skipped,
    }


def _try(engine: QueryEngine, sql: str, skipped: list[str], what: str):
    try:
        return engine.run(sql)
    except QueryError as exc:
        skipped.append(f"{what} could not be completed ({str(exc)[:120]}).")
        return None


# ---- duplicates -------------------------------------------------------------------------
def _check_duplicates(engine, total, issues, skipped):
    result = _try(engine, "SELECT COUNT(*) FROM (SELECT DISTINCT * FROM data)", skipped, "The duplicate-row check")
    if result is None:
        return
    duplicates = total - result.rows[0][0]
    if duplicates <= 0:
        return
    pct = _pct(duplicates, total)
    examples = []
    sample = _try(engine, "SELECT *, COUNT(*) AS copies FROM data GROUP BY ALL HAVING COUNT(*) > 1 ORDER BY copies DESC LIMIT 3",
                  skipped, "Finding example duplicates")
    if sample:
        for row in sample.rows:
            record = dict(zip(sample.columns, row))
            copies = record.pop("copies", None)
            first = ", ".join(f"{k}: {v}" for k, v in list(record.items())[:3])
            examples.append(f"{first} (appears {copies} times)")
    _add = _issue(
        "duplicate_rows", "high" if pct >= 5 else "medium", None, "Duplicate rows",
        f"{duplicates:,} of {total:,} rows ({pct}%) {'is an exact copy' if duplicates == 1 else 'are exact copies'} of another row.",
        "If every row should be a different record (one order per row, say), duplicates inflate counts and totals. "
        "Remove them in your source file, or ask a question that ignores duplicate rows.",
        examples,
        f"{duplicates} rows are exact duplicates of other rows. Do not remove them unless asked, but mention this "
        "in your answer if it could change counts or totals.",
    )
    issues.append(_add)


# ---- per-column statistics (one scan for all columns) ----------------------------------------
def _column_stats(engine, columns, skipped) -> dict[str, dict[str, Any]]:
    parts: list[str] = []
    layout: list[tuple[str, str]] = []  # (column, key) for every selected expression

    def add(name: str, key: str, expression: str) -> None:
        parts.append(expression)
        layout.append((name, key))

    for name, sql_type in columns:
        c, kind = quote_identifier(name), column_kind(sql_type)
        add(name, "nonblank", f"COUNT({c})")
        add(name, "distinct", f"COUNT(DISTINCT {c})")
        if kind == "text":
            add(name, "placeholders", f"COUNT(*) FILTER (WHERE lower(trim({c})) IN ({_PLACEHOLDER_SQL}))")
            add(name, "numeric_ok", f"COUNT(*) FILTER (WHERE TRY_CAST({c} AS DOUBLE) IS NOT NULL)")
            add(name, "date_ok", f"COUNT(*) FILTER (WHERE TRY_CAST({c} AS DATE) IS NOT NULL)")
        elif kind == "number":
            add(name, "q1", f"quantile_cont({c}, 0.25)")
            add(name, "q3", f"quantile_cont({c}, 0.75)")
            add(name, "median", f"quantile_cont({c}, 0.5)")
            add(name, "min", f"MIN({c})")
            add(name, "max", f"MAX({c})")
    result = _try(engine, "SELECT " + ", ".join(parts) + " FROM data", skipped, "The column statistics")
    stats: dict[str, dict[str, Any]] = {name: {"type": t, "kind": column_kind(t)} for name, t in columns}
    if result is not None:
        for (name, key), value in zip(layout, result.rows[0]):
            stats[name][key] = value
    return stats


# ---- blanks, placeholders, mixed types, constant columns ---------------------------------------
def _check_columns(engine, columns, stats, total, issues, skipped):
    for name, _ in columns:
        s = stats[name]
        if "nonblank" not in s:
            continue
        q = quote_identifier(name)
        blanks = total - s["nonblank"]

        # blanks
        if blanks > 0:
            pct = _pct(blanks, total)
            severity = "high" if pct >= 50 else "medium" if pct >= 10 else "low"
            suggestion = (
                "This column is mostly empty. Check whether the export lost data, or ignore the column."
                if severity == "high"
                else "Totals and averages skip blank rows. If a blank really means zero, say so when you ask, "
                     "or fill the blanks in your source file."
            )
            issues.append(_issue(
                "missing_values", severity, name, f"Blank values in {name}",
                f"{blanks:,} of {total:,} rows ({pct}%) {'has' if blanks == 1 else 'have'} no value in this column.", suggestion,
            ))

        # constant column
        if s["nonblank"] >= 2 and s["distinct"] == 1:
            where = "every row" if s["nonblank"] == total else "every row that has a value"
            issues.append(_issue(
                "constant_column", "low", name, f"{name} is the same in {where}",
                "All its values are identical.",
                "It can't explain differences between rows, so you can ignore this column.",
            ))

        if s["kind"] != "text" or s["nonblank"] == 0:
            continue

        # text columns: placeholders / mixed numbers / mixed dates
        placeholders = s.get("placeholders", 0)
        real = s["nonblank"] - placeholders  # values that are not placeholder text
        if real <= 0 and placeholders == 0:
            continue
        numeric_share = s["numeric_ok"] / real if real > 0 else 0
        date_share = s["date_ok"] / real if real > 0 else 0
        numeric_like = real > 0 and numeric_share >= 0.5
        date_like = real > 0 and not numeric_like and date_share >= 0.5
        wanted = "DOUBLE" if numeric_like else "DATE"
        bad = max(0, real - (s["numeric_ok"] if numeric_like else s["date_ok"])) if (numeric_like or date_like) else 0

        if bad > 0:
            examples = _bad_value_examples(engine, q, wanted, skipped)
            what, noun = ("numbers", "numbers") if numeric_like else ("dates", "dates")
            good = real - bad
            issues.append(_issue(
                "mixed_types", "high", name, f"Mixed {what} and text in {name}",
                f"{good:,} values look like {noun}, but {bad:,} {'is' if bad == 1 else 'are'} text"
                + (f" (for example: {', '.join(repr(e) for e in examples[:4])})." if examples else "."),
                "Because of the text values this column is read as text, so it can't be summed or averaged directly. "
                "Check those values (typos? thousands separators such as 1,200?) and fix them in your file, "
                "or ask for the non-numeric ones to be ignored.",
                examples,
                f'Column "{name}" mixes {what} with text ({bad} text values, e.g. {", ".join(repr(e) for e in examples[:3])}). '
                f'It is stored as text: use TRY_CAST("{name}" AS {wanted}) for calculations (text becomes NULL) and mention this.',
            ))
        if placeholders > 0:
            examples = _placeholder_examples(engine, q, skipped)
            polluted = numeric_like or date_like
            shown = ", ".join(repr(e) for e in examples[:4])
            detail = (f"{placeholders:,} row{'s contain' if placeholders != 1 else ' contains'} "
                      f"placeholder text instead of a real value (for example: {shown}).")
            if polluted:
                detail += f" This is why {name} is read as text instead of {'numbers' if numeric_like else 'dates'}."
            issues.append(_issue(
                "placeholder_values", "high" if polluted else "low", name,
                f"Placeholder text in {name}", detail,
                ("Replace these with empty cells in your file, then the column will be read correctly. "
                 "Until then, ask for them to be treated as blank." if polluted else
                 "If a value like \"Unknown\" is a real category for you, ignore this. Otherwise treat these as blank."),
                examples,
                (f'Column "{name}" holds placeholders ({shown}) in {placeholders} rows and is stored as text. '
                 f'Use TRY_CAST("{name}" AS {wanted}) for calculations (placeholders become NULL).') if polluted else
                (f'Column "{name}" uses placeholders ({shown}) in {placeholders} rows; treat them as missing if that matters.'),
            ))


def _bad_value_examples(engine, q, wanted, skipped) -> list[str]:
    result = _try(
        engine,
        f"SELECT {q}, COUNT(*) FROM data WHERE {q} IS NOT NULL AND TRY_CAST({q} AS {wanted}) IS NULL "
        f"AND lower(trim({q})) NOT IN ({_PLACEHOLDER_SQL}) GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5",
        skipped, "Finding example values",
    )
    return [str(r[0]) for r in result.rows] if result else []


def _placeholder_examples(engine, q, skipped) -> list[str]:
    result = _try(
        engine,
        f"SELECT trim({q}), COUNT(*) FROM data WHERE lower(trim({q})) IN ({_PLACEHOLDER_SQL}) GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5",
        skipped, "Finding example placeholders",
    )
    return [str(r[0]) for r in result.rows] if result else []


# ---- outliers --------------------------------------------------------------------------------
def _check_outliers(engine, columns, stats, total, issues, skipped):
    bounds: dict[str, tuple[float, float, float]] = {}
    for name, _ in columns:
        s = stats[name]
        if s["kind"] != "number" or s.get("nonblank", 0) < MIN_ROWS_FOR_OUTLIERS:
            continue
        if looks_like_id(name, s["type"], s["distinct"], s["nonblank"], s.get("min"), s.get("max")):
            continue  # an ID column: "outliers" would be meaningless
        q1, q3, median = (_as_float(s.get(k)) for k in ("q1", "q3", "median"))
        if None in (q1, q3, median) or q3 <= q1:
            continue
        spread = (q3 - q1) * OUTLIER_IQR_MULTIPLIER
        low, high = q1 - spread, q3 + spread
        if math.isfinite(low) and math.isfinite(high):
            bounds[name] = (low, high, median)
    if not bounds:
        return

    parts = [
        f"COUNT(*) FILTER (WHERE {quote_identifier(n)} < {low!r} OR {quote_identifier(n)} > {high!r})"
        for n, (low, high, _) in bounds.items()
    ]
    result = _try(engine, "SELECT " + ", ".join(parts) + " FROM data", skipped, "The unusual-values check")
    if result is None:
        return
    flagged = [(n, int(c)) for n, c in zip(bounds, result.rows[0]) if c]
    for position, (name, count) in enumerate(flagged):
        low, high, median = bounds[name]
        smallest = _as_float(stats[name].get("min"))
        shown_low = max(low, smallest) if smallest is not None else low  # never show a lower bound below the real minimum
        q = quote_identifier(name)
        examples: list[str] = []
        if position < MAX_OUTLIER_EXAMPLE_COLUMNS:
            sample = _try(
                engine,
                f"SELECT {q} FROM data WHERE {q} < {low!r} OR {q} > {high!r} ORDER BY abs({q} - {median!r}) DESC LIMIT 3",
                skipped, "Finding example unusual values",
            )
            examples = [_num(float(r[0])) for r in sample.rows] if sample else []
        pct = _pct(count, stats[name]["nonblank"])
        shown = f" Most extreme: {', '.join(examples)}." if examples else ""
        issues.append(_issue(
            "outliers", "low", name, f"Unusual values in {name}",
            f"{count:,} value{'s' if count != 1 else ''} ({pct}%) are far outside the normal range "
            f"({_num(shown_low)} to {_num(high)}).{shown}",
            "If your data naturally has a few very large values (expensive products, big customers), this is normal. "
            "If they look like typos (an extra zero), fix them in your file or ask for results within the normal range.",
            examples,
        ))


def _as_float(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


# ---- inconsistent spelling -------------------------------------------------------------------------
def _check_inconsistent_text(engine, columns, stats, issues, skipped):
    candidates = [
        n for n, _ in columns
        if stats[n]["kind"] == "text" and 0 < stats[n].get("distinct", 0) <= CATEGORICAL_LIMIT
        and stats[n].get("numeric_ok", 0) < 0.9 * max(1, stats[n].get("nonblank", 1))
    ][:MAX_CATEGORICAL_COLUMNS]
    for name in candidates:
        q = quote_identifier(name)
        result = _try(
            engine,
            f"SELECT k, variants, COUNT(*) OVER () AS groups FROM ("
            f"SELECT lower(trim({q})) AS k, string_agg(DISTINCT {q}, ' | ' ORDER BY {q}) AS variants, COUNT(*) AS n "
            f"FROM data WHERE {q} IS NOT NULL GROUP BY 1 HAVING COUNT(DISTINCT {q}) > 1) ORDER BY n DESC LIMIT 5",
            skipped, "The spelling check",
        )
        if not result or not result.rows:
            continue
        groups = result.rows[0][2]
        examples = [" / ".join(f'"{v}"' for v in str(r[1]).split(" | ")) for r in result.rows]
        issues.append(_issue(
            "inconsistent_text", "medium", name, f"Inconsistent spelling in {name}",
            f"{groups:,} value{'s are' if groups != 1 else ' is'} written in more than one way (capital letters or spaces differ), "
            f"for example {examples[0]}.",
            "Totals by this column will split one group into several. Ask for results grouped without caring about "
            "capitals or spaces, or standardise the values in your file.",
            examples,
            f'Column "{name}" has the same value written differently (e.g. {examples[0]}). '
            f'Group and filter with lower(trim("{name}")).',
        ))


# ---------------------------------------------------------------------------------------
def notes_for_ai(report: dict[str, Any] | None, limit: int = 8) -> list[str]:
    """One-line hints about data problems, to be shown to the AI so its SQL copes with them."""
    if not report:
        return []
    relevant = ("mixed_types", "placeholder_values", "inconsistent_text", "duplicate_rows")
    notes = [i["ai_note"] for i in report.get("issues", []) if i["type"] in relevant and i.get("ai_note")]
    return notes[:limit]


def compute_health_safely(csv_path: Path) -> dict[str, Any]:
    """Run the health check on a stored dataset. Never raises: a failure becomes an "unavailable" report,
    so a problem here can never block an upload."""
    try:
        with QueryEngine(
            csv_path,
            max_rows=settings.query_max_rows,
            timeout_seconds=settings.health_timeout_seconds,
            memory_limit=settings.query_memory_limit,
        ) as engine:
            return run_health_check(engine)
    except QueryError as exc:
        return unavailable_report(f"The health check could not run: {exc}")
    except Exception:
        logger.exception("Health check crashed")
        return unavailable_report("The health check could not run.")
