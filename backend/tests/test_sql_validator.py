import pytest

from app.services.sql_validator import SQLValidationError, validate_sql


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT * FROM data',
        'SELECT "Region", SUM("Sales") AS total FROM data GROUP BY "Region" ORDER BY total DESC LIMIT 5',
        "SELECT 1;",
        "  select count(*) from DATA  ",
        "WITH t AS (SELECT region, sales FROM data) SELECT region, avg(sales) FROM t GROUP BY region",
        "SELECT region FROM data UNION SELECT region FROM data",
        "SELECT a.region FROM data a JOIN data b ON a.region = b.region",
        "SELECT region, sales, rank() OVER (ORDER BY sales DESC) FROM data",
        "SELECT * EXCLUDE (sales) FROM data",
        "FROM data SELECT region",
        "(SELECT region FROM data)",
        "SELECT strftime(CAST(d AS DATE), '%Y-%m') FROM data",
    ],
)
def test_safe_queries_are_accepted(sql):
    assert validate_sql(sql)


def test_trailing_semicolon_is_removed():
    assert validate_sql("SELECT 1;") == "SELECT 1"


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE data",
        "DELETE FROM data",
        "UPDATE data SET sales = 0",
        "INSERT INTO data VALUES (1)",
        "CREATE TABLE x AS SELECT * FROM data",
        "ALTER TABLE data ADD COLUMN z INT",
        "SELECT * FROM data; DROP TABLE data",
        "SELECT 1; SELECT 2",
        "COPY data TO '/tmp/out.csv'",
        "ATTACH '/tmp/other.db'",
        "INSTALL httpfs",
        "PRAGMA version",
        "SET enable_external_access=true",
        "DESCRIBE data",
        "SUMMARIZE data",
        "",
        "   ",
        "this is not sql at all",
    ],
)
def test_dangerous_or_invalid_statements_are_rejected(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM read_csv_auto('x.csv')",
        "SELECT * FROM read_json('x.json')",
        "SELECT * FROM read_parquet('x.parquet')",
        "SELECT * FROM 'secrets.csv'",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM range(1000000)",
        "SELECT * FROM glob('/*')",
        "SELECT read_text('/etc/passwd')",
        "SELECT (SELECT read_text('/etc/passwd'))",
        "SELECT getenv('SECRET_KEY')",
        "SELECT current_setting('enable_external_access')",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM duckdb_tables()",
        "SELECT * FROM query('SELECT 1')",
        "SELECT * FROM query_table('data')",
    ],
)
def test_file_and_system_access_is_rejected(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM users",
        "SELECT * FROM main.data",
        "SELECT * FROM memory.main.data",
        'SELECT * FROM "other.csv"',
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM data WHERE x IN (SELECT y FROM secret_table)",
        "SELECT * FROM data JOIN other ON 1=1",
    ],
)
def test_other_tables_are_rejected(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql)


def test_error_message_is_helpful_for_the_ai():
    with pytest.raises(SQLValidationError, match='only table is "data"'):
        validate_sql("SELECT * FROM customers")


def test_very_long_sql_is_rejected():
    with pytest.raises(SQLValidationError):
        validate_sql("SELECT " + "1," * 5000 + "1")
