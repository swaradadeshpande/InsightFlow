"""Decide whether a piece of AI-written SQL is safe enough to run.

The rule is "fail closed": the SQL is parsed, and unless we positively recognise it
as one read-only SELECT over the `data` table, it is rejected.

This is the FIRST of two layers. The second layer is in query_engine.py: the database
connection itself has file/network access switched off and its settings locked, so
even a query that slipped past this parser could not read files or change anything.
"""
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

TABLE_NAME = "data"
MAX_SQL_LENGTH = 5000

# The statement as a whole must be one of these. (WITH ... SELECT parses as Select.)
_ALLOWED_ROOTS = (exp.Select, exp.SetOperation, exp.Subquery)

# Anything of these kinds anywhere in the tree is rejected.
_BLOCKED_NODE_NAMES = (
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Copy", "Attach",
    "Detach", "Command", "Set", "Pragma", "Describe", "Summarize", "Install", "Use",
    "Transaction", "Commit", "Rollback", "Export", "Analyze", "TruncateTable",
)
_BLOCKED_NODES = tuple(getattr(exp, name) for name in _BLOCKED_NODE_NAMES if hasattr(exp, name))

# Functions that can read files, the environment, or run other SQL.
_BLOCKED_FUNCTIONS = {"getenv", "current_setting", "query", "query_table", "glob", "load_extension"}
_BLOCKED_FUNCTION_PREFIXES = ("read_", "duckdb_", "pragma_", "parquet_", "sniff_", "iceberg_", "delta_")


class SQLValidationError(Exception):
    """The SQL was rejected. The message is written so it can be shown to the AI."""


def validate_sql(sql: str) -> str:
    """Return the SQL ready to run, or raise SQLValidationError."""
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        raise SQLValidationError("The SQL is empty.")
    if len(cleaned) > MAX_SQL_LENGTH:
        raise SQLValidationError(f"The SQL is too long (limit {MAX_SQL_LENGTH} characters).")
    if "\x00" in cleaned:
        raise SQLValidationError("The SQL contains an invalid character.")

    try:
        statements = [s for s in sqlglot.parse(cleaned, read="duckdb") if s is not None]
    except SqlglotError as exc:
        raise SQLValidationError(f"The SQL could not be parsed: {str(exc)[:200]}") from exc

    if len(statements) != 1:
        raise SQLValidationError("Send exactly one SQL statement.")
    root = statements[0]

    if not isinstance(root, _ALLOWED_ROOTS):
        raise SQLValidationError(
            f"Only SELECT queries are allowed (got {type(root).__name__.upper()})."
        )

    cte_names = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    allowed_tables = {TABLE_NAME} | cte_names

    for node in root.walk():
        if isinstance(node, _BLOCKED_NODES):
            raise SQLValidationError(f"{type(node).__name__.upper()} is not allowed.")

        if isinstance(node, exp.Table):
            if not isinstance(node.this, exp.Identifier):
                raise SQLValidationError(
                    "Table functions such as read_csv() or range() are not allowed. "
                    f'Query the table "{TABLE_NAME}" instead.'
                )
            if node.args.get("db") or node.args.get("catalog"):
                raise SQLValidationError(
                    f'Do not qualify the table name. Use just "{TABLE_NAME}".'
                )
            if node.name.lower() not in allowed_tables:
                raise SQLValidationError(
                    f'Unknown table "{node.name}". The only table is "{TABLE_NAME}".'
                )

        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name in _BLOCKED_FUNCTIONS or name.startswith(_BLOCKED_FUNCTION_PREFIXES):
                raise SQLValidationError(f"The function {name}() is not allowed.")

    return cleaned
