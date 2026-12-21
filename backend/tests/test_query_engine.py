import contextlib

import pytest

from app.services.query_engine import QueryEngine, QueryError

CSV = "region,sales,when\nNorth,100,2024-01-05\nSouth,250,2024-02-10\nEast,80,2024-03-15\n"


@pytest.fixture()
def csv_path(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text(CSV, encoding="utf-8")
    return path


def test_schema_uses_real_duckdb_types(csv_path):
    with QueryEngine(csv_path) as engine:
        types = dict(engine.schema())
    assert types["region"] == "VARCHAR"
    assert types["sales"] == "BIGINT"
    assert types["when"] == "DATE"


def test_run_returns_columns_and_json_safe_rows(csv_path):
    with QueryEngine(csv_path) as engine:
        result = engine.run('SELECT region, sales, "when" FROM data ORDER BY sales DESC')
    assert result.columns == ["region", "sales", "when"]
    assert result.rows[0] == ["South", 250, "2024-02-10"]  # date became a string
    assert result.truncated is False


def test_decimals_become_floats(csv_path):
    with QueryEngine(csv_path) as engine:
        result = engine.run("SELECT CAST(sales AS DECIMAL(10,2)) FROM data LIMIT 1")
    assert isinstance(result.rows[0][0], float)


def test_row_limit_sets_truncated_flag(csv_path):
    with QueryEngine(csv_path, max_rows=2) as engine:
        result = engine.run("SELECT * FROM data")
    assert len(result.rows) == 2 and result.truncated is True


def test_sql_errors_become_query_errors_with_useful_text(csv_path):
    with QueryEngine(csv_path) as engine:
        with pytest.raises(QueryError, match="(?i)revenue"):
            engine.run("SELECT revenue FROM data")


def test_slow_queries_are_stopped(csv_path):
    with QueryEngine(csv_path, timeout_seconds=1) as engine:
        with pytest.raises(QueryError, match="took longer"):
            engine.run("SELECT count(*) FROM range(100000000000) a, range(100000) b")


# ---- the second safety layer: even UNVALIDATED sql can't escape ----------------------
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('{path}')",
        "SELECT * FROM '{path}'",
        "COPY data TO '{path}.out.csv'",
        "ATTACH '{path}.db'",
        "SET enable_external_access=true",
        "SET lock_configuration=false",
    ],
)
def test_connection_itself_refuses_file_access_and_setting_changes(csv_path, sql):
    with QueryEngine(csv_path) as engine:
        with pytest.raises(QueryError):
            engine.run(sql.format(path=csv_path))


def test_engine_loads_a_fresh_private_copy_each_time(csv_path):
    with QueryEngine(csv_path) as engine:
        with contextlib.suppress(QueryError):
            engine.run("DELETE FROM data")  # not something the validator would ever allow
    with QueryEngine(csv_path) as engine:
        assert engine.run("SELECT count(*) FROM data").rows == [[3]]
    assert csv_path.read_text(encoding="utf-8") == CSV  # the stored file is never touched


def test_unreadable_file_gives_a_clean_error(tmp_path):
    with pytest.raises(QueryError, match="Could not load"):
        with QueryEngine(tmp_path / "missing.csv"):
            pass


# ---- Yes/No columns keep their labels (found by the benchmark) --------------------------------
def test_yes_no_columns_stay_text_so_the_users_labels_are_not_replaced_by_true_false(tmp_path):
    path = tmp_path / "survey.csv"
    path.write_text("name,smoker,member,flag\nA,Yes,TRUE,y\nB,No,FALSE,n\nC,No,TRUE,y\nD,yes,FALSE,n\n", encoding="utf-8")
    with QueryEngine(path) as engine:
        types = dict(engine.schema())
        assert types["smoker"] == "VARCHAR"  # "Yes"/"No" are kept exactly as typed
        assert types["member"] == "BOOLEAN"  # real true/false is still a boolean
        assert types["flag"] == "VARCHAR"
        assert engine.run('SELECT smoker, COUNT(*) FROM data GROUP BY 1 ORDER BY 1').rows == [["No", 2], ["Yes", 1], ["yes", 1]]
        assert engine.run('SELECT COUNT(*) FROM data WHERE "member"').rows == [[2]]


def test_unusual_column_names_survive_the_yes_no_check(tmp_path):
    path = tmp_path / "odd.csv"
    path.write_text("\"it's \"\"paid\"\"\",n\nYes,1\nNo,2\n", encoding="utf-8")
    with QueryEngine(path) as engine:
        assert dict(engine.schema())['it\'s "paid"'] == "VARCHAR"
        assert engine.run("SELECT COUNT(*) FROM data").rows == [[2]]


def test_files_without_boolean_columns_load_exactly_as_before(tmp_path):
    path = tmp_path / "plain.csv"
    path.write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
    with QueryEngine(path) as engine:
        assert engine.schema() == [("a", "BIGINT"), ("b", "VARCHAR")]
