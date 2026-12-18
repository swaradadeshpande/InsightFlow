import json

import pytest

from app.services.charts import build_chart

COLUMNS = ["Category", "Revenue (INR)", "Segment", "Month", "Units"]
ROWS = [
    ["Technology", 25860111.1, "Consumer", "2024-01-01", 10],
    ["Furniture", 11693580.93, "Corporate", "2024-02-01", 20],
    ["Sports", 907799.56, "Consumer", "2024-03-01", 15],
]


def chart(request, rows=ROWS, columns=COLUMNS, truncated=False):
    return build_chart(request, columns, rows, truncated)


def test_bar_chart_uses_the_real_rows_and_neutral_field_names():
    outcome = chart({"type": "bar", "x": "Category", "y": "Revenue (INR)", "title": "Revenue by category"})
    spec = outcome.chart["spec"]
    assert outcome.chart["type"] == "bar" and outcome.note is None
    assert spec["data"]["values"] == [
        {"c0": "Technology", "c1": 25860111.1},
        {"c0": "Furniture", "c1": 11693580.93},
        {"c0": "Sports", "c1": 907799.56},
    ]
    assert spec["encoding"]["x"]["title"] == "Category" and spec["encoding"]["y"]["title"] == "Revenue (INR)"
    assert spec["encoding"]["x"]["field"] == "c0"  # "Revenue (INR)" never becomes a field path
    assert spec["title"]["text"] == "Revenue by category"


def test_spec_contains_no_urls_or_expressions():
    spec = chart({"type": "bar", "x": "Category", "y": "Revenue (INR)", "color": "Segment"}).chart["spec"]
    text = json.dumps(spec)
    assert "http" not in text.replace("https://vega.github.io/schema/vega-lite/v6.json", "")
    assert '"url"' not in text and '"expr"' not in text and "labelExpr" not in text


def test_column_names_match_case_insensitively():
    assert chart({"type": "bar", "x": "category", "y": "REVENUE (inr)"}).chart is not None


def test_default_title_when_none_given():
    assert chart({"type": "bar", "x": "Category", "y": "Revenue (INR)"}).chart["spec"]["title"]["text"] == "Revenue (INR) by Category"


def test_many_or_long_categories_become_a_horizontal_bar_chart():
    rows = [[f"Category number {i}", i * 10.0] for i in range(1, 12)]
    spec = chart({"type": "bar", "x": "c", "y": "v"}, rows=rows, columns=["c", "v"]).chart["spec"]
    assert "y" in spec["encoding"] and spec["encoding"]["y"]["field"] == "c0" and spec["encoding"]["x"]["field"] == "c1"
    assert spec["encoding"]["y"]["sort"] == "-x"


def test_few_short_categories_stay_vertical_and_sorted_by_value():
    spec = chart({"type": "bar", "x": "c", "y": "v"}, rows=[["A", 1], ["B", 5], ["C", 3]], columns=["c", "v"]).chart["spec"]
    assert spec["encoding"]["x"]["field"] == "c0" and spec["encoding"]["x"]["sort"] == "-y"


def test_line_chart_detects_dates():
    spec = chart({"type": "line", "x": "Month", "y": "Revenue (INR)"}).chart["spec"]
    assert spec["encoding"]["x"]["type"] == "temporal" and spec["encoding"]["x"]["scale"] == {"type": "utc"}


def test_line_chart_with_text_x_keeps_query_order():
    spec = chart({"type": "line", "x": "Category", "y": "Units"}).chart["spec"]
    assert spec["encoding"]["x"]["type"] == "ordinal" and spec["encoding"]["x"]["sort"] is None


def test_scatter_needs_a_numeric_x():
    assert chart({"type": "scatter", "x": "Units", "y": "Revenue (INR)"}).chart is not None
    outcome = chart({"type": "scatter", "x": "Category", "y": "Revenue (INR)"})
    assert outcome.chart is None and "numeric x" in outcome.note


def test_pie_chart_and_its_limits():
    assert chart({"type": "pie", "x": "Category", "y": "Revenue (INR)"}).chart["spec"]["encoding"]["theta"]["field"] == "c1"
    negative = chart({"type": "pie", "x": "c", "y": "v"}, rows=[["A", 5], ["B", -2]], columns=["c", "v"])
    assert negative.chart is None and "negative" in negative.note
    many = chart({"type": "pie", "x": "c", "y": "v"}, rows=[[f"s{i}", 1] for i in range(13)], columns=["c", "v"])
    assert many.chart is None and "slices" in many.note


def test_color_column_adds_a_color_encoding():
    spec = chart({"type": "bar", "x": "Category", "y": "Revenue (INR)", "color": "Segment"}).chart["spec"]
    assert spec["encoding"]["color"] == {"field": "c2", "type": "nominal", "title": "Segment"}


@pytest.mark.parametrize(
    "request_, reason",
    [
        ({"type": "donut", "x": "Category", "y": "Units"}, "not a chart type"),
        ({"type": "bar", "x": "Nope", "y": "Units"}, "aren't in the query result"),
        ({"type": "bar", "x": "Category", "y": "Segment"}, "isn't a number"),
        ({"type": "bar", "x": "Category", "y": "Units", "color": "Nope"}, "colour column"),
        ({"type": "bar", "x": "Category"}, "aren't in the query result"),
    ],
)
def test_unusable_requests_are_skipped_with_a_reason(request_, reason):
    outcome = chart(request_)
    assert outcome.chart is None and reason in outcome.note and outcome.note.startswith("No chart")


def test_too_many_bars_or_colours_or_too_few_rows_are_skipped():
    many = chart({"type": "bar", "x": "c", "y": "v"}, rows=[[f"x{i}", 1] for i in range(31)], columns=["c", "v"])
    assert many.chart is None and "unreadable" in many.note
    colours = chart({"type": "bar", "x": "c", "y": "v", "color": "g"}, rows=[["a", 1, f"g{i}"] for i in range(13)], columns=["c", "v", "g"])
    assert colours.chart is None
    assert chart({"type": "bar", "x": "c", "y": "v"}, rows=[["a", 1]], columns=["c", "v"]).chart is None
    assert chart({"type": "bar", "x": "c", "y": "v"}, rows=[["a", None], ["b", None]], columns=["c", "v"]).chart is None


def test_nothing_happens_when_there_is_no_request():
    for nothing in (None, "bar chart please", [], 5):
        outcome = chart(nothing)
        assert outcome.chart is None and outcome.note is None


def test_truncated_results_get_an_honest_note():
    outcome = chart({"type": "bar", "x": "Category", "y": "Units"}, truncated=True)
    assert outcome.chart["note"] == "This chart shows only the first 3 rows. The query returned more."


def test_spec_is_json_serialisable():
    json.dumps(chart({"type": "line", "x": "Month", "y": "Units", "color": "Segment"}).chart)
