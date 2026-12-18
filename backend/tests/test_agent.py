import json

import pytest

from app.services.agent import SYSTEM_PROMPT, parse_action, run_agent
from app.services.llm_client import LLMClient
from app.services.query_engine import QueryEngine
from app.services.schema_context import build_schema_context

ROWS = [("North", 100), ("South", 250), ("East", 80), ("West", 300), ("Central", 40),
        ("SECRET_ROW_SIX", 9999), ("SECRET_ROW_SEVEN", 7777)]


@pytest.fixture()
def setup(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text("region,sales\n" + "\n".join(f"{r},{s}" for r, s in ROWS) + "\n", encoding="utf-8")
    with QueryEngine(path) as engine:
        context = build_schema_context(engine)
        yield engine, context


class FakeLLM(LLMClient):
    """Replies with a pre-written script and records everything it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, messages):
        self.calls.append([dict(m) for m in messages])
        return self.replies.pop(0)


def sql(q):
    return json.dumps({"action": "run_sql", "sql": q})


def answer(text):
    return json.dumps({"action": "answer", "answer": text})


def ask(setup, replies, **kwargs):
    engine, context = setup
    llm = FakeLLM(replies)
    return run_agent("What is the total?", engine, context, llm, **kwargs), llm


# ---- happy path -----------------------------------------------------------------------
def test_question_to_sql_to_answer(setup):
    result, llm = ask(setup, [sql("SELECT sum(sales) AS total FROM data"), answer("Total sales are 18,546.")])
    assert result.status == "answered" and result.grounded is True
    assert result.sql == "SELECT sum(sales) AS total FROM data"
    assert result.rows == [[18546]] and result.columns == ["total"]
    assert [s.type for s in result.steps] == ["query", "answer"]
    assert len(llm.calls) == 2
    # the second call carried the query result back to the AI
    assert "18546" in llm.calls[1][-1]["content"]


def test_ai_can_run_several_queries_before_answering(setup):
    result, _ = ask(setup, [sql("SELECT count(*) FROM data"), sql("SELECT max(sales) FROM data"), answer("Done")])
    assert result.status == "answered" and result.rows == [[9999]]


def test_json_in_code_fences_or_with_chatter_is_accepted(setup):
    fenced = "```json\n" + sql("SELECT 1 AS one") + "\n```"
    chatty = "Sure! Here you go: " + answer("ok") + " Hope that helps."
    result, _ = ask(setup, [fenced, chatty])
    assert result.status == "answered" and result.rows == [[1]]


# ---- the rule: the AI never receives the whole dataset ------------------------------------
def test_ai_only_sees_five_sample_rows_not_the_whole_table(setup):
    _, llm = ask(setup, [answer("Can't tell")])
    first_message = llm.calls[0][0]["content"]
    assert "North" in first_message  # row 1 (a sample row) is there
    assert "SECRET_ROW_SIX" not in first_message and "SECRET_ROW_SEVEN" not in first_message
    assert "7 rows" in first_message  # it is told how big the table is


def test_query_results_sent_to_ai_are_capped(setup):
    result, llm = ask(setup, [sql("SELECT * FROM data"), answer("ok")], llm_result_rows=3)
    sent = llm.calls[1][-1]["content"]
    assert "7 row(s) returned, first 3 shown" in sent
    assert "SECRET_ROW_SEVEN" not in sent
    assert len(result.rows) == 7  # the user's table still has everything


# ---- self-correction ------------------------------------------------------------------
def test_recovers_from_a_database_error(setup):
    result, llm = ask(setup, [sql("SELECT sum(revenue) FROM data"), sql("SELECT sum(sales) FROM data"), answer("18546")])
    assert result.status == "answered" and result.failures == 1
    assert [s.type for s in result.steps] == ["retry", "query", "answer"]
    assert "revenue" in llm.calls[1][-1]["content"].lower()  # the AI was told what went wrong


def test_dangerous_sql_is_rejected_and_never_run(setup):
    engine, _ = setup
    result, _ = ask(setup, [sql("DROP TABLE data"), sql("SELECT count(*) FROM data"), answer("7 rows")])
    assert result.status == "answered" and result.failures == 1
    detail = result.steps[0].detail.lower()
    assert result.steps[0].type == "retry"
    assert "only select" in detail or "not allowed" in detail
    assert engine.run("SELECT count(*) FROM data").rows == [[7]]  # table untouched


def test_file_reading_sql_is_rejected(setup):
    result, _ = ask(setup, [sql("SELECT * FROM read_csv('/etc/passwd')"), answer("sorry")])
    assert result.steps[0].type == "retry" and result.grounded is False


def test_recovers_from_malformed_reply(setup):
    result, _ = ask(setup, ["I think the answer is 42", sql("SELECT 1"), answer("ok")])
    assert result.status == "answered" and result.failures == 1


def test_gives_up_gracefully_after_max_retries(setup):
    bad = sql("SELECT nope FROM data")
    result, llm = ask(setup, [bad] * 10, max_retries=3)
    assert result.status == "failed" and result.grounded is False
    assert result.failures == 4  # first try + 3 retries
    assert len(llm.calls) == 4  # and then it stopped asking
    assert "couldn't get a working answer" in result.answer
    assert "nope" in result.answer.lower()  # last error is explained


def test_empty_result_gets_one_second_chance(setup):
    result, llm = ask(setup, [
        sql("SELECT * FROM data WHERE region = 'north-east'"),
        sql("SELECT * FROM data WHERE region ILIKE 'north'"),
        answer("North sold 100."),
    ])
    assert result.status == "answered" and result.rows == [["North", 100]]
    assert "no rows" in llm.calls[1][-1]["content"]


def test_an_empty_result_is_accepted_if_it_happens_twice(setup):
    empty = sql("SELECT * FROM data WHERE region = 'Mars'")
    result, _ = ask(setup, [empty, empty, answer("No sales in Mars.")])
    assert result.status == "answered" and result.rows == []


# ---- honest labelling -------------------------------------------------------------------
def test_answer_without_any_query_is_marked_not_grounded(setup):
    result, _ = ask(setup, [answer("This table has no weather data.")])
    assert result.status == "answered" and result.grounded is False and result.sql is None


def test_step_limit_stops_runaway_loops_and_returns_last_result(setup):
    result, llm = ask(setup, [sql("SELECT 1"), sql("SELECT 2"), sql("SELECT 3")], max_steps=3)
    assert len(llm.calls) == 3
    assert result.status == "failed" and "ran out of steps" in result.answer
    assert result.rows == [[3]] and result.grounded is False


def test_prompt_tells_the_ai_to_treat_data_as_data():
    assert "DATA" in SYSTEM_PROMPT and "ignore them" in SYSTEM_PROMPT


@pytest.mark.parametrize("raw", ["", "hello", "[]", '{"action": "dance"}', '{"action": "run_sql"}',
                                 '{"action": "run_sql", "sql": "  "}', '{"action": "answer", "answer": ""}'])
def test_parse_action_rejects_bad_replies(raw):
    from app.services.agent import AgentFormatError
    with pytest.raises(AgentFormatError):
        parse_action(raw)


# ---- Phase 3: progress, chart requests, chat memory ---------------------------------------
from app.services.agent import HistoryItem, format_history  # noqa: E402


def test_progress_events_follow_the_work(setup):
    events = []
    result, _ = ask(
        setup,
        [sql("SELECT nope FROM data"), sql("SELECT sum(sales) FROM data"), answer("done")],
        progress=lambda stage, message: events.append(stage),
    )
    assert events == ["writing_query", "running_query", "fixing_query", "running_query", "query_done", "reviewing"]
    assert result.status == "answered"


def test_chart_request_is_passed_through_when_there_is_a_result(setup):
    chart = {"type": "bar", "x": "region", "y": "sales"}
    reply = json.dumps({"action": "answer", "answer": "ok", "chart": chart})
    result, _ = ask(setup, [sql("SELECT region, sales FROM data LIMIT 3"), reply])
    assert result.chart_request == chart


def test_chart_request_is_dropped_without_any_query_or_when_malformed(setup):
    chart = {"type": "bar", "x": "region", "y": "sales"}
    result, _ = ask(setup, [json.dumps({"action": "answer", "answer": "no data used", "chart": chart})])
    assert result.chart_request is None
    result, _ = ask(setup, [sql("SELECT 1"), json.dumps({"action": "answer", "answer": "ok", "chart": "bar chart please"})])
    assert result.status == "answered" and result.chart_request is None


def test_earlier_questions_are_shown_to_the_ai_as_text_only(setup):
    history = [HistoryItem("Total sales?", "SELECT sum(sales) FROM data", "It is 18,546.")]
    _, llm = ask(setup, [answer("ok")], history=history)
    first = llm.calls[0][0]["content"]
    assert "EARLIER IN THIS CHAT" in first and "Total sales?" in first and "SELECT sum(sales)" in first
    assert first.rstrip().endswith("QUESTION: What is the total?")
    assert "SECRET_ROW_SIX" not in first  # still no raw rows


def test_history_text_is_clipped_and_flattened():
    text = format_history([HistoryItem("q" * 1000, "SELECT\n1", "line1\nline2 " + "a" * 1000)])
    assert "\nline2" not in text and len(text) < 1500


def test_empty_history_adds_nothing():
    assert format_history([]) == ""
