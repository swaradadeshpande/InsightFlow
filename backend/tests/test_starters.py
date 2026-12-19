import json

import pytest

from app.services.llm_client import LLMClient, LLMError
from app.services.query_engine import QueryEngine
from app.services.starters import STARTER_SYSTEM_PROMPT, basic_questions, clean_questions, generate_ai_questions

CSV = (
    "order_id,region,segment,sales,profit,order_date\n"
    + "\n".join(
        f"{i},{['North', 'South', 'East'][i % 3]},{['A', 'B'][i % 2]},{100 + i * 3},{(i * 7) % 40},2024-0{1 + i % 6}-1{i % 9}"
        for i in range(1, 31)
    )
    + "\n"
)


class FakeLLM(LLMClient):
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, system, messages):
        self.calls.append((system, messages))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture()
def engine(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text(CSV, encoding="utf-8")
    with QueryEngine(path) as e:
        yield e


def test_basic_questions_use_the_real_columns(engine):
    questions = basic_questions(engine, 8)
    text = " | ".join(questions)
    assert questions[0] == "How many rows are in this dataset?"
    assert "sales" in text and "region" in text
    assert any("line chart" in q for q in questions)  # there is a date column
    assert any("scatter" in q for q in questions)  # two numeric columns
    assert "order id" not in text.lower()  # IDs are not suggested as things to total
    assert all(10 <= len(q) <= 160 for q in questions) and len(set(questions)) == len(questions)


def test_basic_questions_respect_the_count_and_tiny_tables(engine, tmp_path):
    assert len(basic_questions(engine, 3)) == 3
    path = tmp_path / "tiny.csv"
    path.write_text("a\nx\n", encoding="utf-8")
    with QueryEngine(path) as e:
        assert basic_questions(e, 6) == ["How many rows are in this dataset?"]


def test_ai_questions_are_cleaned_and_limited(engine):
    reply = json.dumps({"questions": ["Which region sold the most last quarter?", "short", "Which region sold the most last quarter?",
                                      42, "What is the average profit for each segment?", "x" * 300,
                                      "How did monthly sales change across the year? Show a line chart."]})
    llm = FakeLLM(reply)
    questions = generate_ai_questions(engine, llm, 2)
    assert questions == ["Which region sold the most last quarter?", "What is the average profit for each segment?"]
    system, messages = llm.calls[0]
    assert system == STARTER_SYSTEM_PROMPT and "Table:" in messages[0]["content"]


def test_ai_questions_survive_code_fences_and_garbage(engine):
    assert generate_ai_questions(engine, FakeLLM('```json\n{"questions": ["What is the total profit by region?"]}\n```'), 6) == ["What is the total profit by region?"]
    assert generate_ai_questions(engine, FakeLLM("sorry, I can't"), 6) == []
    assert generate_ai_questions(engine, FakeLLM('{"questions": "not a list"}'), 6) == []


def test_provider_errors_propagate(engine):
    with pytest.raises(LLMError):
        generate_ai_questions(engine, FakeLLM(LLMError("down")), 6)


def test_clean_questions_handles_odd_input():
    assert clean_questions(None, 5) == [] and clean_questions({"a": 1}, 5) == []
    assert clean_questions(["  Which   region  is best?  "], 5) == ["Which region is best?"]
