import json

import pytest

from app.services.llm_client import LLMClient
from app.services.query_engine import QueryEngine
from app.services.schema_context import build_schema_context
from app.services.verify import VERIFY_SYSTEM_PROMPT, compare_results, run_verification, values_match

CSV = "region,sales\nNorth,100\nSouth,250\nEast,80\nWest,300\nCentral,40\nSECRET_ROW_SIX,9999\n"


def cmp(a, b, cols_a=("x", "y"), cols_b=("x", "y"), truncated=False):
    return compare_results(a, list(cols_a), b, list(cols_b), truncated=truncated)


# ---- the comparison engine -------------------------------------------------------------------
def test_identical_results_match():
    assert cmp([["A", 1], ["B", 2]], [["A", 1], ["B", 2]]).status == "match"


def test_row_order_does_not_matter():
    assert cmp([["A", 1], ["B", 2]], [["B", 2], ["A", 1]]).status == "match"


def test_column_names_do_not_matter():
    assert cmp([["A", 1]], [["A", 1]], ("category", "revenue"), ("label", "total")).status == "match"


def test_column_order_does_not_matter():
    outcome = cmp([["A", 1, 5.5]], [[5.5, "A", 1]], ("a", "b", "c"), ("c", "a", "b"))
    assert outcome.status == "match"


def test_extra_columns_in_either_result_are_allowed_and_mentioned():
    wider = cmp([["A", 1]], [["A", 1, "extra"]], ("a", "b"), ("a", "b", "c"))
    assert wider.status == "match" and "extra columns" in wider.summary
    assert cmp([["A", 1, "extra"]], [["A", 1]], ("a", "b", "c"), ("a", "b")).status == "match"


@pytest.mark.parametrize("a, b", [(64.17, 64.1688312), (18546.0, 18546.3), (1234.5, 1234.5000001), (0.08, 0.0809)])
def test_rounding_differences_are_tolerated(a, b):
    assert values_match(a, b) is True


@pytest.mark.parametrize("a, b", [(0.0809, 0.0850), (64.17, 64.27), (18546, 18466), (100, 101), (5, 5.5)])
def test_real_differences_are_not_hidden(a, b):
    assert values_match(a, b) is False


def test_integers_must_match_exactly():
    assert values_match(1500, 1500) and not values_match(1500, 1501)
    assert values_match(1500, 1500.0)


def test_text_ignores_case_and_spaces_and_numbers_compare_with_numeric_text():
    assert values_match(" North ", "north") and values_match("2024", 2024) and values_match(None, None)
    assert not values_match(None, 0) and not values_match("a", "b")


def test_single_value_disagreement_is_explained():
    outcome = cmp([[18546]], [[18466]], ("t",), ("t",))
    assert outcome.status == "differs"
    assert outcome.summary == "The two methods disagree: the first gave 18,546, the second gave 18,466."


def test_multi_row_disagreement_lists_the_rows():
    outcome = cmp([["N", 10], ["S", 20], ["E", 30]], [["N", 10], ["S", 25], ["E", 30]])
    assert outcome.status == "differs" and "1 of 3 rows" in outcome.summary
    assert outcome.details == ["first method: S | 20 vs second method: S | 25"]


def test_the_first_and_second_method_are_never_swapped_even_if_the_second_is_wider():
    outcome = cmp([["S", 20]], [["S", 25, "extra"]], ("a", "b"), ("a", "b", "c"))
    assert outcome.status == "differs" and "first gave S | 20, the second gave S | 25" in outcome.summary
    reverse = cmp([["S", 25, "extra"]], [["S", 20]], ("a", "b", "c"), ("a", "b"))
    assert "the first gave S | 25, the second gave S | 20" in reverse.summary


def test_large_numbers_are_not_mistaken_for_several_values():
    outcome = cmp([[40300199.92]], [[28188780.57]], ("t",), ("t",))
    assert "the first gave 40,300,199.92, the second gave 28,188,780.57" in outcome.summary and "(" not in outcome.summary


def test_different_row_counts_differ():
    outcome = cmp([["A", 1], ["B", 2]], [["A", 1]])
    assert outcome.status == "differs" and "2 rows" in outcome.summary and "1 row" in outcome.summary


def test_the_same_values_paired_differently_are_caught():
    # the same categories and the same numbers, but attached to different categories
    assert cmp([["A", 1], ["B", 2]], [["A", 2], ["B", 1]]).status == "differs"


def test_unrelated_columns_differ_and_empty_results_match():
    assert cmp([["A", 1]], [["Z", 9]]).status == "differs"
    assert cmp([], [], ("x",), ("x",)).status == "match"
    assert cmp([["A"]], [], ("x",), ("x",)).status == "differs"


def test_truncated_results_are_inconclusive_not_guessed():
    outcome = cmp([["A", 1]], [["A", 1]], truncated=True)
    assert outcome.status == "inconclusive" and "cut off" in outcome.summary


def test_nulls_are_compared():
    assert cmp([["A", None]], [["A", None]]).status == "match"
    assert cmp([["A", None]], [["A", 0]]).status == "differs"


# ---- the second-method loop --------------------------------------------------------------------
class FakeLLM(LLMClient):
    def __init__(self, replies):
        self.replies, self.calls, self.systems = list(replies), [], []

    def complete(self, system, messages):
        self.systems.append(system)
        self.calls.append([dict(m) for m in messages])
        return self.replies.pop(0)


def sql(q):
    return json.dumps({"sql": q})


@pytest.fixture()
def engine_and_context(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text(CSV, encoding="utf-8")
    with QueryEngine(path) as engine:
        yield engine, build_schema_context(engine)


def verify(engine_and_context, replies, original=(["total"], [[10769]]), truncated=False, **kw):
    engine, context = engine_and_context
    llm = FakeLLM(replies)
    cols, rows = original
    return run_verification("What is the total?", cols, rows, truncated, engine, context, llm, **kw), llm


def test_agreeing_second_method_is_a_match(engine_and_context):
    outcome, _ = verify(engine_and_context, [sql("SELECT SUM(sales) FROM data")])
    assert outcome.status == "match" and outcome.sql == "SELECT SUM(sales) FROM data" and outcome.rows == [[10769]]
    assert outcome.attempts == 1


def test_disagreeing_second_method_is_reported_with_both_values(engine_and_context):
    outcome, _ = verify(engine_and_context, [sql("SELECT SUM(sales) FROM data WHERE region <> 'West'")], original=(["t"], [[10769]]))
    assert outcome.status == "differs" and "10,769" in outcome.summary and "10,469" in outcome.summary


def test_second_method_never_sees_the_first_query_or_its_result(engine_and_context):
    _, llm = verify(engine_and_context, [sql("SELECT SUM(sales) FROM data")], original=(["t"], [[10769]]))
    prompt = llm.calls[0][0]["content"]
    assert "10769" not in prompt and "10,769" not in prompt
    assert llm.systems[0] == VERIFY_SYSTEM_PROMPT and "FROM SCRATCH" in VERIFY_SYSTEM_PROMPT
    assert "QUESTION: What is the total?" in prompt


def test_second_method_still_only_sees_five_sample_rows(engine_and_context):
    _, llm = verify(engine_and_context, [sql("SELECT 1")])
    assert "SECRET_ROW_SIX" not in llm.calls[0][0]["content"]


def test_a_broken_second_query_is_retried(engine_and_context):
    outcome, llm = verify(engine_and_context, [sql("SELECT SUM(nope) FROM data"), sql("SELECT SUM(sales) FROM data")])
    assert outcome.status == "match" and outcome.attempts == 2
    assert "nope" in llm.calls[1][-1]["content"].lower()


def test_dangerous_second_queries_are_rejected_like_any_other(engine_and_context):
    outcome, _ = verify(engine_and_context, [sql("DROP TABLE data"), sql("SELECT * FROM read_csv('/etc/passwd')"), sql("DELETE FROM data")], max_retries=2)
    assert outcome.status == "failed" and "NOT double-checked" in outcome.summary


def test_malformed_replies_are_retried_then_given_up_on(engine_and_context):
    outcome, llm = verify(engine_and_context, ["no idea", '{"nosql": 1}', "still no"], max_retries=2)
    assert outcome.status == "failed" and len(llm.calls) == 3 and outcome.attempts == 3


def test_truncated_original_is_inconclusive(engine_and_context):
    outcome, _ = verify(engine_and_context, [sql("SELECT SUM(sales) FROM data")], truncated=True)
    assert outcome.status == "inconclusive"


def test_progress_is_reported(engine_and_context):
    stages = []
    verify(engine_and_context, [sql("SELECT SUM(sales) FROM data")], progress=lambda s, m: stages.append(s))
    assert stages == ["verifying", "running_query", "comparing"]
