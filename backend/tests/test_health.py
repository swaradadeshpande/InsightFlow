import pytest

from app.services.health import notes_for_ai, run_health_check
from app.services.query_engine import QueryEngine

DIRTY = """order_id,region,amount,quantity,order_date,status,notes,country,price
1,North,100,2,2024-01-05,paid,,India,10
2,north ,120,3,2024-01-06,paid,gift,India,11
3,South,N/A,1,2024-01-07,paid,,India,10
4,South,90,4,2024-01-08,Paid,,India,12
5,East,1500,2,2024-01-09,paid,,India,11
5,East,1500,2,2024-01-09,paid,,India,11
6,West,110,abc,2024-01-10,paid,,India,10
7,North,95,2,2024-01-11,paid,,India,12
8,South,105,3,not a date,paid,,India,11
9,East,98,1,2024-01-13,paid,,India,10
10,West,102,2,2024-01-14,paid,,India,13
11,North,99,2,2024-01-15,paid,,India,11
12,South,101,5,2024-01-16,paid,,India,12
13,East,97,2,2024-01-17,paid,,India,10
14,West,103,1,2024-01-18,paid,,India,9999
"""

CLEAN = "id,region,sales\n" + "\n".join(f"{i},{r},{100 + (i * 7) % 23}" for i, r in enumerate(["N", "S", "E", "W"] * 6, 1)) + "\n"


def report_for(tmp_path, text):
    path = tmp_path / "d.csv"
    path.write_text(text, encoding="utf-8")
    with QueryEngine(path) as engine:
        return run_health_check(engine)


def find(report, kind, column=None):
    matches = [i for i in report["issues"] if i["type"] == kind and i["column"] == column]
    return matches[0] if matches else None


@pytest.fixture()
def dirty(tmp_path):
    return report_for(tmp_path, DIRTY)


def test_clean_data_reports_no_issues_and_says_what_was_checked(tmp_path):
    report = report_for(tmp_path, CLEAN)
    assert report["status"] == "clean" and report["issues"] == []
    assert report["summary"] == {"high": 0, "medium": 0, "low": 0, "total": 0}
    assert report["rows_checked"] == 24 and len(report["checked"]) >= 6 and report["notes"]


def test_duplicate_rows(dirty):
    issue = find(dirty, "duplicate_rows")
    assert issue["severity"] == "high"  # 1 of 15 rows = 6.7%
    assert "1 of 15 rows" in issue["detail"] and "exact copy" in issue["detail"]
    assert "appears 2 times" in issue["examples"][0]


def test_blank_values_and_severity(dirty):
    notes = find(dirty, "missing_values", "notes")
    assert notes["severity"] == "high" and "14 of 15 rows (93.3%)" in notes["detail"]
    assert find(dirty, "missing_values", "region") is None  # a column with no blanks has no issue


def test_placeholder_text_in_a_number_column_is_high_severity_and_explains_why_it_is_text(dirty):
    issue = find(dirty, "placeholder_values", "amount")
    assert issue["severity"] == "high" and "'N/A'" in issue["detail"]
    assert "read as text instead of numbers" in issue["detail"]
    assert 'TRY_CAST("amount" AS DOUBLE)' in issue["ai_note"]


def test_mixed_numbers_and_text(dirty):
    issue = find(dirty, "mixed_types", "quantity")
    assert issue["severity"] == "high" and "14 values look like numbers, but 1 is text" in issue["detail"]
    assert issue["examples"] == ["abc"] and "TRY_CAST" in issue["ai_note"]


def test_mixed_dates_and_text(dirty):
    issue = find(dirty, "mixed_types", "order_date")
    assert "Mixed dates" in issue["title"] and issue["examples"] == ["not a date"]
    assert 'AS DATE' in issue["ai_note"]


def test_inconsistent_spelling_is_found_with_examples(dirty):
    region = find(dirty, "inconsistent_text", "region")
    assert region["severity"] == "medium" and '"North" / "north "' in region["examples"][0]
    status = find(dirty, "inconsistent_text", "status")
    assert '"Paid" / "paid"' in status["examples"][0]
    assert 'lower(trim("region"))' in region["ai_note"]


def test_outliers_are_found_but_only_as_low_priority(dirty):
    issue = find(dirty, "outliers", "price")
    assert issue["severity"] == "low" and "9,999" in issue["detail"]
    assert "naturally has a few very large values" in issue["suggestion"]


def test_an_outlier_lower_bound_is_never_below_the_real_minimum(dirty):
    # all prices are positive, so the "normal range" must not start at a negative number
    assert "(-" not in find(dirty, "outliers", "price")["detail"]


def test_constant_columns_are_noted_but_a_single_filled_cell_is_not_constant(dirty):
    assert find(dirty, "constant_column", "country")["severity"] == "low"
    assert find(dirty, "constant_column", "notes") is None  # only one value exists at all


def test_text_that_is_really_a_number_is_not_flagged(tmp_path):
    report = report_for(tmp_path, "code,n\n" + "\n".join(f"{i:03d},{i}" for i in range(1, 30)) + "\n")
    assert [i for i in report["issues"] if i["column"] == "code"] == []  # "001" style IDs are fine


def test_issues_are_sorted_most_serious_first_and_summarised(dirty):
    severities = [i["severity"] for i in dirty["issues"]]
    assert severities == sorted(severities, key=["high", "medium", "low"].index)
    assert dirty["status"] == "attention"
    assert dirty["summary"]["total"] == len(dirty["issues"]) == sum(dirty["summary"][s] for s in ("high", "medium", "low"))


def test_only_low_priority_issues_means_status_minor(tmp_path):
    values = [10, 11, 12, 10, 11, 12, 10, 11, 12, 10, 11, 12, 100000]
    report = report_for(tmp_path, "id,price\n" + "\n".join(f"{i},{v}" for i, v in enumerate(values, 1)) + "\n")
    assert report["status"] == "minor" and [i["type"] for i in report["issues"]] == ["outliers"]


def test_the_report_is_json_serialisable(dirty):
    import json
    json.dumps(dirty)


def test_wide_tables_are_capped_and_the_report_says_so(tmp_path):
    header = ",".join(f"c{i}" for i in range(65))
    rows = "\n".join(",".join(str(r + i) for i in range(65)) for r in range(5))
    report = report_for(tmp_path, header + "\n" + rows + "\n")
    assert any("first 60 of 65 columns" in s for s in report["skipped"])


def test_unusual_column_names_do_not_break_the_check(tmp_path):
    report = report_for(tmp_path, 'Sales (INR),"a ""quoted"" name"\n1,x\n1,x\n2,y\n')
    assert report["status"] in ("clean", "minor", "attention")  # it ran without raising


def test_notes_for_the_ai_include_only_sql_relevant_problems(dirty):
    notes = notes_for_ai(dirty)
    text = "\n".join(notes)
    assert 'TRY_CAST("quantity"' in text and 'lower(trim("region"))' in text and "exact duplicates" in text
    assert not any("notes" in n and "blank" in n for n in notes)  # blanks/outliers/constants are not AI notes
    assert notes_for_ai(None) == [] and notes_for_ai({"issues": []}) == []


# ---- the ID rule shared with starter questions ------------------------------------------------
from app.services.schema_context import looks_like_id  # noqa: E402


@pytest.mark.parametrize("name", ["id", "ID", "order_id", "Order ID", "id_number", "customer id"])
def test_names_that_say_id_are_ids(name):
    assert looks_like_id(name, "BIGINT", 5, 10, 1, 99)


def test_a_gapless_integer_sequence_is_an_id_but_a_unique_measure_is_not():
    assert looks_like_id("row", "BIGINT", 20, 20, 1, 20)
    assert not looks_like_id("sales", "BIGINT", 20, 20, 100, 9000)  # unique values with gaps: a real measure
    assert not looks_like_id("sales", "DOUBLE", 20, 20, 1.0, 20.0)  # floats are never IDs by position
    assert not looks_like_id("paid", "VARCHAR", 3, 3, None, None)
    assert not looks_like_id("grid", "BIGINT", 3, 3, 1, 9)  # "grid" only ends in "id"


def test_outliers_are_found_in_a_unique_integer_measure_but_never_in_an_id_column(tmp_path):
    amounts = [100 + i * 3 for i in range(1, 20)] + [900000]
    text = "seq,amount\n" + "\n".join(f"{i},{a}" for i, a in enumerate(amounts, 1)) + "\n"
    report = report_for(tmp_path, text)
    assert find(report, "outliers", "amount") is not None
    assert find(report, "outliers", "seq") is None
