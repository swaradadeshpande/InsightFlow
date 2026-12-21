"""Run SQL on an uploaded dataset using DuckDB, inside a locked-down connection.

For every question we create a fresh in-memory DuckDB database and copy the dataset's
CSV into a table called `data`. Then, BEFORE any AI-written SQL runs, we:
  - switch off all file and network access (enable_external_access=false)
  - lock the configuration so SQL can't switch it back on
  - cap memory and threads
Each query also has a time limit and a row limit.

Honest note: this is an in-memory database that is locked down, not a file opened
with DuckDB's read_only flag. The data table is a throwaway copy, so even a write
could only change this one request's private copy, never your stored file.
"""
import threading
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import duckdb

from app.services.profiling import to_py

_MAX_CELL_CHARS = 2000
_MAX_ERROR_CHARS = 600


class QueryError(Exception):
    """The query failed. The message is written so it can be shown to the AI."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    truncated: bool  # True if more rows existed than we returned


class QueryEngine:
    def __init__(
        self,
        csv_path: Path,
        *,
        max_rows: int = 500,
        timeout_seconds: int = 15,
        memory_limit: str = "512MB",
        threads: int = 2,
    ):
        self._csv_path = csv_path
        self._max_rows = max_rows
        self._timeout = timeout_seconds
        self._memory_limit = memory_limit
        self._threads = threads
        self._con: duckdb.DuckDBPyConnection | None = None

    # ---- lifecycle -------------------------------------------------------
    def __enter__(self) -> "QueryEngine":
        self._con = duckdb.connect(":memory:")
        try:
            self._con.execute(f"SET memory_limit='{self._memory_limit}'")
            self._con.execute(f"SET threads={int(self._threads)}")
            # sample_size=-1 reads the whole file to decide column types, so a text
            # value on row 50,000 can't break a column that looked numeric at the top.
            keep_as_text = self._yes_no_columns()
            overrides = ""
            if keep_as_text:
                pairs = ", ".join("'" + name.replace("'", "''") + "': 'VARCHAR'" for name in keep_as_text)
                overrides = f", types={{{pairs}}}"
            self._con.execute(
                f"CREATE TABLE data AS SELECT * FROM read_csv(?, header=true, sample_size=-1{overrides})",
                [str(self._csv_path)],
            )
        except duckdb.Error as exc:
            self.__exit__()
            raise QueryError(f"Could not load the dataset for analysis: {str(exc)[:300]}") from exc
        # Lock down only AFTER the data is loaded (loading needs file access).
        self._con.execute("SET enable_external_access=false")
        self._con.execute("SET lock_configuration=true")
        return self

    def __exit__(self, *exc_info) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    def _yes_no_columns(self) -> list[str]:
        """Columns that DuckDB would load as BOOLEAN only because they hold "Yes"/"No".

        DuckDB's CSV detection turns a Yes/No column into True/False, which silently changes the
        user's labels. Real true/false columns are fine, so only columns containing yes/no are kept as text.
        """
        path = str(self._csv_path)
        described = self._con.execute("DESCRIBE SELECT * FROM read_csv(?, header=true, sample_size=-1)", [path]).fetchall()
        keep: list[str] = []
        for name, sql_type, *_ in described:
            if sql_type != "BOOLEAN":
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            values = self._con.execute(
                f"SELECT DISTINCT lower(trim({quoted})) FROM read_csv(?, header=true, all_varchar=true, sample_size=-1) "
                f"WHERE {quoted} IS NOT NULL",
                [path],
            ).fetchall()
            if {v[0] for v in values} & {"yes", "no"}:
                keep.append(name)
        return keep

    # ---- use -------------------------------------------------------------
    def schema(self) -> list[tuple[str, str]]:
        """(column name, DuckDB type) for every column of the data table."""
        rows = self._con.execute("DESCRIBE data").fetchall()
        return [(row[0], row[1]) for row in rows]

    def run(self, sql: str) -> QueryResult:
        """Run ONE already-validated query. Raises QueryError on failure or timeout."""
        cursor = self._con.cursor()
        timer = threading.Timer(self._timeout, cursor.interrupt)
        timer.start()
        try:
            cursor.execute(sql)
            columns = [d[0] for d in cursor.description]
            fetched = cursor.fetchmany(self._max_rows + 1)
        except duckdb.InterruptException as exc:
            raise QueryError(
                f"The query took longer than {self._timeout} seconds and was stopped. "
                "Try a simpler query."
            ) from exc
        except duckdb.Error as exc:
            raise QueryError(str(exc)[:_MAX_ERROR_CHARS]) from exc
        finally:
            timer.cancel()
            cursor.close()

        truncated = len(fetched) > self._max_rows
        rows = [[_clean(v) for v in row] for row in fetched[: self._max_rows]]
        return QueryResult(columns=columns, rows=rows, truncated=truncated)


def _clean(value):
    if isinstance(value, Decimal):
        value = float(value)
    value = to_py(value)
    if isinstance(value, str) and len(value) > _MAX_CELL_CHARS:
        return value[:_MAX_CELL_CHARS] + "…"
    return value
