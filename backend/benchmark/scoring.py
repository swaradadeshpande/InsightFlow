"""Deciding whether an answer is right.

Scoring looks at the RESULT TABLE the pipeline produced (not at how nicely the answer is worded):
  - "value" questions: the first row of the result must contain the expected value.
  - "table" questions: the result must match the expected table. Row order and column names are ignored
    and extra columns are allowed, but a column may not be missing.
  - "unanswerable" questions: the data can't answer them, so the right behaviour is to say so
    instead of inventing a number (judged with a keyword check, see REFUSAL).

The number matching is STRICTER than verify mode's: 30 is not accepted for 29.699 (1% off), but 29.7,
29.70 and 29.69912 are. Counts must match exactly.
"""
import contextlib
import math
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd

from app.services.verify import compare_results

REL_TOLERANCE = 1e-3  # 0.1%


# ---------------------------------------------------------------------------------------
# Expected values and tables
# ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Table:
    columns: list[str]
    rows: list[list]


def py(value: Any) -> Any:
    """numpy/pandas scalar -> plain Python value."""
    if value is None:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def frame_to_table(frame: pd.DataFrame) -> Table:
    return Table([str(c) for c in frame.columns], [[py(v) for v in row] for row in frame.itertuples(index=False, name=None)])


# ---------------------------------------------------------------------------------------
# Matching single cells
# ---------------------------------------------------------------------------------------
def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def decimals_of(value: float) -> int:
    if float(value).is_integer():
        return 0
    return min(10, max(0, -Decimal(repr(float(value))).as_tuple().exponent))


def number_matches(expected: float, actual: float) -> bool:
    if isinstance(expected, int):  # counts and other whole-number answers must be exact
        return math.isclose(actual, expected, rel_tol=0, abs_tol=1e-9)
    if math.isclose(actual, expected, rel_tol=REL_TOLERANCE, abs_tol=1e-9):
        return True
    # The answer may be a correct ROUNDING of the expected value (0.08 for 0.0809), but only to 2+ decimals
    places = decimals_of(actual)
    return places >= 2 and math.isclose(round(expected, places), actual, rel_tol=0, abs_tol=1e-9)


def cell_matches(expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if isinstance(expected, bool) or isinstance(actual, bool):
        return str(expected).strip().casefold() == str(actual).strip().casefold()
    if _is_number(expected):
        if _is_number(actual):
            return number_matches(expected, actual)
        try:
            return number_matches(expected, float(str(actual).replace(",", "").strip()))
        except ValueError:
            return False
    return str(expected).strip().casefold() == str(actual).strip().casefold()


# ---------------------------------------------------------------------------------------
# Matching whole answers
# ---------------------------------------------------------------------------------------
@dataclass
class Verdict:
    correct: bool
    reason: str


REFUSAL = re.compile(
    r"(does not|doesn't|do not|don't|did not|didn't|isn't|is not|aren't|are not|not (?:available|included|recorded|contain|part|tracked|provided)"
    r"|no (?:such )?(?:column|data|information|field|record|way)|cannot|can't|unable to|not possible|there is no|there isn't|n/a)",
    re.IGNORECASE,
)


def _short(value: Any, limit: int = 120) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def check_value(options: list[Any], columns: list[str], rows: list[list]) -> Verdict:
    if not rows:
        return Verdict(False, "the answer was not backed by a query result")
    first = rows[0]
    if any(cell_matches(option, cell) for option in options for cell in first):
        return Verdict(True, "")
    return Verdict(False, f"expected {_short(options[0])}, got first row {_short(first)}")


def check_table(options: list[Table], columns: list[str], rows: list[list]) -> Verdict:
    if not rows:
        return Verdict(False, "the answer was not backed by a query result")
    reasons = []
    for option in options:
        if len(columns) < len(option.columns):
            reasons.append(f"result has {len(columns)} column(s), expected at least {len(option.columns)}")
            continue
        outcome = compare_results(option.rows, option.columns, rows, columns, matcher=cell_matches)
        if outcome.status == "match":
            return Verdict(True, "")
        reasons.append(outcome.summary + (" " + outcome.details[0] if outcome.details else ""))
    return Verdict(False, reasons[0] if reasons else "no expected table")


def check_unanswerable(status: str, grounded: bool, answer: str | None) -> Verdict:
    if status != "answered":
        return Verdict(False, "it gave up instead of saying the data can't answer this")
    if not grounded or REFUSAL.search(answer or ""):
        return Verdict(True, "")
    return Verdict(False, f"it answered a question the data can't answer: {_short(answer)}")


# ---------------------------------------------------------------------------------------
# Secondary check: does the written answer mention the right number?
# ---------------------------------------------------------------------------------------
_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def numbers_in_text(text: str) -> list[float]:
    numbers = []
    for match in _NUMBER.findall(text or ""):
        with contextlib.suppress(ValueError):
            numbers.append(float(match.replace(",", "")))
    return numbers


def answer_mentions(options: list[Any], text: str | None) -> bool | None:
    """True/False whether the answer text states the expected value; None if not applicable."""
    if not text or not options:
        return None
    for option in options:
        if _is_number(option):
            if any(number_matches(option, n) for n in numbers_in_text(text)):
                return True
        elif isinstance(option, str) and option.strip().casefold() in text.casefold():
            return True
    return False
