import pytest

from benchmark.scoring import (
    Table, answer_mentions, cell_matches, check_table, check_unanswerable, check_value, number_matches, numbers_in_text,
)


# ---- numbers ---------------------------------------------------------------------------
@pytest.mark.parametrize("expected, actual", [
    (29.69911764705882, 29.7), (29.69911764705882, 29.70), (29.69911764705882, 29.6991176), (64.1686918460329, 64.17),
    (0.0809, 0.08), (1500, 1500), (1500, 1500.0), (40300199.92, 40300199.92), (6300.0, 6300), (5.533333333, 5.53),
])
def test_correct_answers_and_correct_roundings_match(expected, actual):
    assert number_matches(expected, actual)


@pytest.mark.parametrize("expected, actual", [
    (29.69911764705882, 30), (29.69911764705882, 29.0), (64.1686918460329, 64.3), (0.0809, 0.09), (1500, 1501),
    (1500, 1499.5), (83, 5.53), (0.2424, 24.24),  # a fraction is not a percentage
])
def test_wrong_or_sloppy_answers_do_not_match(expected, actual):
    assert not number_matches(expected, actual)


def test_counts_must_be_exact():
    assert number_matches(83, 83) and not number_matches(83, 83.4) and not number_matches(83, 84)


def test_cells_compare_text_ignoring_case_and_spaces_and_numeric_text():
    assert cell_matches("West", " west ") and cell_matches(2025, "2025") and cell_matches(1234.5, "1,234.5")
    assert not cell_matches("West", "East") and not cell_matches(2025, "abc") and not cell_matches(None, 0)
    assert cell_matches(None, None) and cell_matches(True, "true") and not cell_matches(True, False)


# ---- value questions ---------------------------------------------------------------------------
def test_value_question_looks_at_the_first_row_only():
    assert check_value([1500], ["n"], [[1500]]).correct
    assert check_value(["West"], ["r", "total"], [["West", 12863189.75], ["South", 12111419.35]]).correct
    wrong_order = check_value(["West"], ["r", "total"], [["South", 12111419.35], ["West", 12863189.75]])
    assert not wrong_order.correct and "expected 'West'" in wrong_order.reason


def test_value_question_accepts_any_listed_alternative():
    assert check_value(["Southampton", "S"], ["t"], [["S"]]).correct
    assert not check_value(["Southampton", "S"], ["t"], [["Cherbourg"]]).correct


def test_value_question_with_no_result_is_wrong():
    verdict = check_value([5], [], [])
    assert not verdict.correct and "not backed by a query result" in verdict.reason


# ---- table questions ---------------------------------------------------------------------------
EXPECTED = Table(["region", "total"], [["East", 6420105.46], ["North", 8905485.36], ["South", 12111419.35]])


def test_table_matches_regardless_of_order_names_and_extra_columns():
    shuffled = [["South", 12111419.35], ["East", 6420105.46], ["North", 8905485.36]]
    assert check_table([EXPECTED], ["r", "t"], shuffled).correct
    with_extra = [["East", 6420105.46, 1], ["North", 8905485.36, 2], ["South", 12111419.35, 3]]
    assert check_table([EXPECTED], ["a", "b", "c"], with_extra).correct


def test_table_with_a_missing_column_is_wrong_even_if_the_numbers_exist():
    totals_only = [[6420105.46], [8905485.36], [12111419.35]]
    verdict = check_table([EXPECTED], ["total"], totals_only)
    assert not verdict.correct and "expected at least 2" in verdict.reason


def test_table_with_a_wrong_number_or_wrong_row_count_is_wrong():
    assert not check_table([EXPECTED], ["r", "t"], [["East", 6420105.46], ["North", 8905485.36], ["South", 12000000.0]]).correct
    assert not check_table([EXPECTED], ["r", "t"], [["East", 6420105.46], ["North", 8905485.36]]).correct


def test_table_rounding_is_accepted_but_sloppy_numbers_are_not():
    rounded = [["East", 6420105.5], ["North", 8905485.4], ["South", 12111419.4]]
    assert check_table([EXPECTED], ["r", "t"], rounded).correct
    sloppy = [["East", 6420105], ["North", 8905485], ["South", 12111419]]
    assert check_table([EXPECTED], ["r", "t"], sloppy).correct  # off by <0.1%: still the right numbers
    assert not check_table([EXPECTED], ["r", "t"], [["East", 6.4e6], ["North", 8.9e6], ["South", 12.1e6]]).correct


def test_table_accepts_any_listed_alternative():
    by_number = Table(["pclass", "n"], [[1, 216], [2, 184], [3, 491]])
    by_name = Table(["class", "n"], [["First", 216], ["Second", 184], ["Third", 491]])
    assert check_table([by_number, by_name], ["c", "n"], [["First", 216], ["Second", 184], ["Third", 491]]).correct
    assert check_table([by_number, by_name], ["c", "n"], [[3, 491], [1, 216], [2, 184]]).correct


# ---- questions the data cannot answer -------------------------------------------------------------
def test_saying_the_data_cannot_answer_is_correct():
    assert check_unanswerable("answered", False, "This dataset has no customer satisfaction score.").correct
    assert check_unanswerable("answered", True, "There is no column for the waiter, so I can't tell.").correct


def test_inventing_an_answer_or_giving_up_is_wrong():
    invented = check_unanswerable("answered", True, "The captain was Edward Smith with 9 tips.")
    assert not invented.correct and "can't answer" in invented.reason
    assert not check_unanswerable("failed", False, "I couldn't get a working answer.").correct


# ---- does the written answer state the number? --------------------------------------------------------
def test_numbers_are_found_in_written_answers_with_commas_and_percent_signs():
    assert numbers_in_text("Sales were ₹1,28,63,189.75 (5.53%) across 1500 orders") == [12863189.75, 5.53, 1500.0]
    assert answer_mentions([5.533333], "About 5.53% of orders were returned.") is True
    assert answer_mentions([5.533333], "About 6% of orders were returned.") is False
    assert answer_mentions(["West"], "The West region leads.") is True
    assert answer_mentions([5], None) is None and answer_mentions([], "text") is None
