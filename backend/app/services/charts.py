"""Turn a chart request into a Vega-Lite chart specification.

How charts work:
  - The AI only says WHAT to draw: {"type": "bar", "x": "Category", "y": "Revenue", ...}.
  - THIS code builds the real chart specification, and puts the real rows of the query result
    into it. The AI never writes data points, so it can't invent or misquote numbers in a chart.
  - Column names are validated against the result, and the spec only ever contains inline data:
    no URLs, no expressions, nothing the browser would have to fetch or evaluate.
  - Fields are stored under neutral keys (c0, c1, ...) with the real names used only as labels,
    because column names like "Sales (INR)" or "a.b" would otherwise confuse Vega-Lite's field syntax.

A chart is optional. If the request can't be drawn sensibly, we skip it and say why.
Supported: bar, line, scatter, pie. (No histograms: they need every raw row, and results are capped.)
"""
import re
from dataclasses import dataclass
from typing import Any

SCHEMA = "https://vega.github.io/schema/vega-lite/v6.json"
CHART_TYPES = ("bar", "line", "scatter", "pie")
MAX_BAR_CATEGORIES = 30
MAX_PIE_SLICES = 12
MAX_COLOR_GROUPS = 12
_HORIZONTAL_IF_MORE_THAN = 8
_HORIZONTAL_IF_LABEL_LONGER = 14
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?$")


@dataclass
class ChartOutcome:
    chart: dict | None  # {"type", "spec", "note"} or None
    note: str | None  # why there is no chart (or a caveat about it)


def _skip(reason: str) -> ChartOutcome:
    return ChartOutcome(None, f"No chart: {reason}")


def _find_column(name: Any, columns: list[str]) -> int | None:
    if not isinstance(name, str):
        return None
    if name in columns:
        return columns.index(name)
    lowered = [c.lower() for c in columns]
    if lowered.count(name.lower()) == 1:
        return lowered.index(name.lower())
    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _kind(values: list[Any]) -> str:
    present = [v for v in values if v is not None]
    if not present:
        return "empty"
    if all(_is_number(v) for v in present):
        return "quantitative"
    if all(isinstance(v, str) and _ISO_DATE.match(v) for v in present):
        return "temporal"
    return "nominal"


def _label(name: str) -> str:
    return name if len(name) <= 60 else name[:59] + "…"


def build_chart(request: Any, columns: list[str], rows: list[list], truncated: bool = False) -> ChartOutcome:
    if not isinstance(request, dict):
        return ChartOutcome(None, None)

    chart_type = str(request.get("type", "")).lower().strip()
    if chart_type not in CHART_TYPES:
        return _skip(f'"{chart_type or "?"}" is not a chart type I can draw (bar, line, scatter, pie).')

    x_index = _find_column(request.get("x"), columns)
    y_index = _find_column(request.get("y"), columns)
    if x_index is None or y_index is None:
        return _skip("the chart asked for columns that aren't in the query result.")
    color_index = None
    if request.get("color") not in (None, ""):
        color_index = _find_column(request.get("color"), columns)
        if color_index is None:
            return _skip("the chart asked for a colour column that isn't in the query result.")
    if chart_type == "pie":
        color_index = None  # pie slices are coloured by the x column already

    # keep only rows that have a y value
    kept = [r for r in rows if r[y_index] is not None]
    if len(kept) < 2:
        return _skip("a chart needs at least 2 rows with values.")

    y_values = [r[y_index] for r in kept]
    if not all(_is_number(v) for v in y_values):
        return _skip(f'"{columns[y_index]}" isn\'t a number, so it can\'t be plotted.')

    x_values = [r[x_index] for r in kept]
    x_kind = _kind(x_values)
    if x_kind == "empty":
        return _skip("the x column has no values.")

    # ---- per-type checks -------------------------------------------------------------
    if chart_type == "scatter" and x_kind != "quantitative":
        return _skip(f'a scatter plot needs a numeric x column, but "{columns[x_index]}" isn\'t numeric.')

    distinct_x = len({str(v) for v in x_values})
    if chart_type == "bar" and distinct_x > MAX_BAR_CATEGORIES:
        return _skip(f"{distinct_x} bars would be unreadable. Ask for the top 10, for example.")
    if chart_type == "pie":
        if any(v < 0 for v in y_values):
            return _skip("a pie chart can't show negative values.")
        if distinct_x > MAX_PIE_SLICES:
            return _skip(f"{distinct_x} slices would be unreadable. Ask for the top few instead.")
        if sum(y_values) <= 0:
            return _skip("the values add up to zero.")

    color_kind = None
    if color_index is not None:
        color_values = [r[color_index] for r in kept]
        if len({str(v) for v in color_values}) > MAX_COLOR_GROUPS:
            return _skip(f"more than {MAX_COLOR_GROUPS} colour groups would be unreadable.")
        color_kind = "nominal"

    # ---- data, stored under neutral keys ------------------------------------------------
    used = [x_index, y_index] + ([color_index] if color_index is not None else [])
    keys = {idx: f"c{n}" for n, idx in enumerate(used)}
    data = [{keys[i]: r[i] for i in used} for r in kept]
    x_key, y_key = keys[x_index], keys[y_index]
    x_title, y_title = _label(columns[x_index]), _label(columns[y_index])

    big = max(abs(v) for v in y_values) >= 1000
    y_format = ",.0f" if big else ",.2~f"

    title = request.get("title")
    title = " ".join(title.split())[:120] if isinstance(title, str) and title.strip() else None
    if title is None:
        title = f"{y_title} vs {x_title}" if chart_type == "scatter" else f"{y_title} by {x_title}"

    x_def: dict[str, Any] = {"field": x_key, "title": x_title}
    y_def: dict[str, Any] = {"field": y_key, "type": "quantitative", "title": y_title, "axis": {"format": y_format}}
    tooltip = [
        {"field": x_key, "title": x_title, "type": "quantitative" if x_kind == "quantitative" else "nominal"},
        {"field": y_key, "title": y_title, "type": "quantitative", "format": ",.2f"},
    ]
    encoding: dict[str, Any]
    mark: Any

    if chart_type == "bar":
        mark = {"type": "bar"}
        x_def["type"] = "ordinal" if x_kind in ("quantitative", "temporal") else "nominal"
        longest = max(len(str(v)) for v in x_values)
        horizontal = (
            x_kind == "nominal" and (distinct_x > _HORIZONTAL_IF_MORE_THAN or longest > _HORIZONTAL_IF_LABEL_LONGER)
        )
        if horizontal:  # categories down the side: far easier to read long names
            category_axis = dict(x_def)
            if color_index is None:
                category_axis["sort"] = "-x"  # biggest bar on top
            encoding = {"y": category_axis, "x": y_def}
        else:
            if x_kind == "nominal" and color_index is None:
                x_def["sort"] = "-y"
            x_def["axis"] = {"labelAngle": -35 if longest > 6 else 0}
            encoding = {"x": x_def, "y": y_def}
    elif chart_type == "line":
        mark = {"type": "line", "point": True}
        if x_kind == "temporal":
            x_def.update({"type": "temporal", "scale": {"type": "utc"}})
        elif x_kind == "quantitative":
            x_def["type"] = "quantitative"
        else:
            x_def.update({"type": "ordinal", "sort": None})  # keep the order the query returned
        encoding = {"x": x_def, "y": y_def}
    elif chart_type == "scatter":
        mark = {"type": "point", "filled": True, "size": 60, "opacity": 0.7}
        x_def.update({"type": "quantitative", "axis": {"format": ",.2~f" if max(abs(v) for v in x_values) < 1000 else ",.0f"}})
        encoding = {"x": x_def, "y": y_def}
    else:  # pie
        mark = {"type": "arc", "innerRadius": 0, "stroke": "#fff"}
        encoding = {
            "theta": {"field": y_key, "type": "quantitative", "title": y_title},
            "color": {"field": x_key, "type": "nominal", "title": x_title},
        }
        tooltip = [
            {"field": x_key, "title": x_title, "type": "nominal"},
            {"field": y_key, "title": y_title, "type": "quantitative", "format": ",.2f"},
        ]

    if color_index is not None:
        color_key = keys[color_index]
        color_title = _label(columns[color_index])
        encoding["color"] = {"field": color_key, "type": color_kind, "title": color_title}
        tooltip.append({"field": color_key, "title": color_title, "type": "nominal"})
    encoding["tooltip"] = tooltip

    spec = {
        "$schema": SCHEMA,
        "width": "container",
        "height": 320,
        "autosize": {"type": "fit", "contains": "padding"},
        "title": {"text": title, "anchor": "start"},
        "data": {"values": data},
        "mark": mark,
        "encoding": encoding,
    }

    note = None
    if truncated:
        note = f"This chart shows only the first {len(kept)} rows. The query returned more."
    return ChartOutcome({"type": chart_type, "spec": spec, "note": note}, note)
