import json

import pytest

from app.services.profiling import ProfilingError, profile_csv

CSV = """id,name,price,qty,signup,active,notes
1,Asha,10.5,3,2024-01-05,True,
2,Ravi,20.25,,2024-02-10,False,
3,Asha,15.0,5,2024-03-15,True,
4,Meera,,7,2024-04-01,True,
5,Ravi,30.0,9,2024-05-20,False,
6,Kabir,12.0,2,2024-06-11,True,
"""


@pytest.fixture()
def profile(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text(CSV, encoding="utf-8")
    return profile_csv(path)


def column(profile, name):
    return next(c for c in profile["columns"] if c["name"] == name)


def test_counts(profile):
    assert profile["row_count"] == 6
    assert profile["column_count"] == 7


def test_types_are_detected(profile):
    assert column(profile, "id")["type"] == "integer"
    assert column(profile, "name")["type"] == "text"
    assert column(profile, "price")["type"] == "float"
    assert column(profile, "signup")["type"] == "datetime"
    assert column(profile, "active")["type"] == "boolean"
    assert column(profile, "notes")["type"] == "empty"


def test_integer_column_with_a_blank_is_still_integer(profile):
    qty = column(profile, "qty")
    assert qty["type"] == "integer"
    assert qty["null_count"] == 1


def test_null_counts_and_percent(profile):
    price = column(profile, "price")
    assert price["null_count"] == 1
    assert price["null_percent"] == round(100 / 6, 2)


def test_numeric_stats(profile):
    stats = column(profile, "id")["stats"]
    assert stats["min"] == 1 and stats["max"] == 6
    assert stats["mean"] == 3.5 and stats["median"] == 3.5


def test_text_top_values(profile):
    top = column(profile, "name")["stats"]["top_values"]
    assert top[0]["count"] == 2 and top[0]["value"] in ("Asha", "Ravi")


def test_datetime_range(profile):
    stats = column(profile, "signup")["stats"]
    assert stats["min"].startswith("2024-01-05")
    assert stats["max"].startswith("2024-06-11")


def test_sample_rows_are_limited_and_json_safe(profile):
    assert len(profile["sample_rows"]) == 5
    assert profile["sample_rows"][1]["qty"] is None  # NaN became null
    json.dumps(profile)  # raises if anything is not JSON-serialisable


def test_file_with_only_headers_is_rejected(tmp_path):
    path = tmp_path / "headers_only.csv"
    path.write_text("a,b,c\n", encoding="utf-8")
    with pytest.raises(ProfilingError):
        profile_csv(path)
