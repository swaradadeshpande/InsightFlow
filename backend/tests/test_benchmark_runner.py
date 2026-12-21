import json
import re

import pytest

from app.services.llm_client import LLMClient, LLMError
from app.services.verify import VERIFY_SYSTEM_PROMPT
from benchmark import runner
from benchmark.cases import CASES, select_cases
from benchmark.datasets import is_available
from benchmark.report import console_summary, render_markdown, summarize
from benchmark.runner import RunConfig, evaluate, main

BY_QUESTION = {c.question: c for c in CASES}
AVAILABLE = [c for c in CASES if is_available(c.dataset)]


def question_of(messages):
    return re.search(r"QUESTION: (.+)$", messages[0]["content"], re.MULTILINE).group(1)


class Oracle(LLMClient):
    """A perfect assistant: replies with the hand-written reference SQL (and refuses unanswerable questions)."""

    def complete(self, system, messages):
        case = BY_QUESTION[question_of(messages)]
        if system == VERIFY_SYSTEM_PROMPT:
            return json.dumps({"sql": case.sql})
        if case.kind == "unanswerable":
            return json.dumps({"action": "answer", "answer": "The dataset does not contain that information."})
        if len(messages) == 1:
            return json.dumps({"action": "run_sql", "sql": case.sql})
        return json.dumps({"action": "answer", "answer": "Here is the result."})


class Saboteur(LLMClient):
    """A bad assistant: always runs SELECT 1 and presents it as the answer."""

    def complete(self, system, messages):
        if system == VERIFY_SYSTEM_PROMPT:
            return json.dumps({"sql": "SELECT 1"})
        if len(messages) == 1:
            return json.dumps({"action": "run_sql", "sql": "SELECT 1"})
        return json.dumps({"action": "answer", "answer": "The answer is 1."})


class Flaky(LLMClient):
    def __init__(self, fail_first):
        self.oracle, self.calls, self.fail_first = Oracle(), 0, fail_first

    def complete(self, system, messages):
        self.calls += 1
        if self.calls <= self.fail_first:
            raise LLMError("The AI provider is overloaded.")
        return self.oracle.complete(system, messages)


def run(cases, llm, **config):
    records = []
    evaluate(cases, llm, RunConfig(delay=0, **config), records.append, sleep=lambda s: None)
    return records


def test_a_perfect_assistant_scores_100_percent_on_every_available_question():
    records = run(AVAILABLE, Oracle())
    wrong = [(r["id"], r["reason"]) for r in records if r["verdict"] != "correct"]
    assert not wrong and len(records) == len(AVAILABLE) >= 23
    summary = summarize(records)
    assert summary["accuracy"] == 1.0 and summary["errors"] == 0


def test_a_useless_assistant_scores_zero_so_the_benchmark_cannot_be_passed_by_accident():
    records = run(AVAILABLE, Saboteur())
    assert [r["id"] for r in records if r["verdict"] == "correct"] == []
    assert summarize(records)["accuracy"] == 0.0


def test_provider_errors_are_excluded_from_accuracy_not_counted_as_wrong():
    cases = select_cases(ids=["sales-01", "sales-02", "sales-03", "sales-04"])
    records = run(cases, Flaky(fail_first=1))
    assert [r["verdict"] for r in records] == ["error", "correct", "correct", "correct"]
    summary = summarize(records)
    assert summary["accuracy"] == 1.0 and summary["scored"] == 3 and summary["errors"] == 1


def test_it_stops_early_after_repeated_provider_failures(capsys):
    cases = select_cases(datasets=["sales"])
    records = run(cases, Flaky(fail_first=999))
    assert len(records) == runner.MAX_CONSECUTIVE_PROVIDER_ERRORS and all(r["verdict"] == "error" for r in records)
    assert "Stopping early" in capsys.readouterr().out


def test_retries_are_counted_when_a_correct_answer_needed_them():
    class FailsOnce(Oracle):
        def __init__(self):
            self.seen = set()

        def complete(self, system, messages):
            case = BY_QUESTION[question_of(messages)]
            if system != VERIFY_SYSTEM_PROMPT and len(messages) == 1 and case.id not in self.seen:
                self.seen.add(case.id)
                return json.dumps({"action": "run_sql", "sql": "SELECT nope FROM data"})
            if "That query did not work" in messages[-1]["content"]:  # the retry: now write the right query
                return json.dumps({"action": "run_sql", "sql": case.sql})
            return super().complete(system, messages)

    records = run(select_cases(ids=["sales-01"]), FailsOnce())
    assert records[0]["verdict"] == "correct" and records[0]["failures"] == 1
    assert summarize(records)["needed_retry"] == ["sales-01"]
    without = run(select_cases(ids=["sales-01"]), FailsOnce(), max_retries=0)
    assert without[0]["verdict"] == "incorrect"  # no retries: the first failure ends the question


def test_verify_results_are_recorded_and_summarised():
    cases = select_cases(ids=["sales-01", "sales-02", "sales-07"])
    good = run(cases, Oracle(), verify=True)
    assert [r["verify"]["status"] for r in good] == ["match"] * 3
    bad = run(cases, Saboteur(), verify=True)
    assert all(r["verify"]["status"] == "match" for r in bad)  # the saboteur is consistently wrong: verify can't see that
    v = summarize(bad)["verify"]
    assert v["passed"] == 3 and v["passed_correct"] == 0  # exactly the limit that the README warns about


def test_records_hold_what_is_needed_to_debug_a_failure():
    record = run(select_cases(ids=["sales-02"]), Saboteur())[0]
    assert record["verdict"] == "incorrect" and "expected 40300199.92" in record["reason"]
    assert record["sql"] == "SELECT 1" and record["answer"] and record["llm_calls"] == 2 and record["seconds"] >= 0
    json.dumps(record)


def test_the_report_has_the_headline_tables_failures_and_caveats():
    records = run(select_cases(datasets=["sales"], ids=["sales-01", "sales-02", "sales-na"]), Saboteur(), verify=True)
    meta = {"provider": "fake", "model": "m", "date": "2026-12-19", "max_retries": 3, "max_steps": 8, "verify": True}
    text = render_markdown(summarize(records), records, meta)
    for expected in ("# InsightFlow benchmark report", "**Accuracy: 0/3 = 0.0%**", "## By dataset", "## By question type",
                     "## Verify mode", "## Wrong answers (3)", "```sql", "## Caveats", "SAME model"[:4]):
        assert expected in text
    assert "Accuracy: 0/3" in console_summary(summarize(records), meta)


def test_the_report_copes_with_nothing_scored():
    records = run(select_cases(ids=["sales-01"]), Flaky(fail_first=99))
    text = render_markdown(summarize(records), records, {"provider": "p", "model": "m", "date": "d", "max_retries": 3, "max_steps": 8, "verify": False})
    assert "No question could be scored" in text and "Provider errors (1)" in text


# ---- the command line ------------------------------------------------------------------------------------------
@pytest.fixture()
def results_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(runner, "build_llm_client", lambda settings: Oracle())
    return tmp_path


def test_check_only_needs_no_ai(capsys):
    assert main(["--check-only", "--datasets", "sales"]) == 0
    assert "22/22 reference queries agree" in capsys.readouterr().out


def test_a_full_command_line_run_writes_results_and_a_report(results_dir, capsys):
    assert main(["--datasets", "sales", "--limit", "4", "--yes", "--delay", "0"]) == 0
    jsonl = next(results_dir.glob("*.jsonl"))
    lines = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in lines] == ["sales-01", "sales-02", "sales-03", "sales-04"] and all(r["verdict"] == "correct" for r in lines)
    assert "Accuracy: 4/4" in capsys.readouterr().out and "Accuracy: 4/4 = 100.0%" in jsonl.with_suffix(".md").read_text(encoding="utf-8")


def test_resume_only_runs_what_is_missing(results_dir, capsys):
    target = results_dir / "run.jsonl"
    main(["--datasets", "sales", "--limit", "2", "--yes", "--delay", "0", "--resume", str(target)])
    capsys.readouterr()
    main(["--datasets", "sales", "--limit", "4", "--yes", "--delay", "0", "--resume", str(target)])
    out = capsys.readouterr().out
    assert "2 to run, 2 already done" in out
    assert len(target.read_text(encoding="utf-8").splitlines()) == 4


def test_comparing_with_and_without_retries_makes_two_reports(results_dir):
    assert main(["--datasets", "sales", "--limit", "2", "--yes", "--delay", "0", "--max-retries", "0,3"]) == 0
    assert len(list(results_dir.glob("*_r0.jsonl"))) == 1 and len(list(results_dir.glob("*_r3.jsonl"))) == 1


def test_without_an_ai_configured_it_explains_instead_of_crashing(monkeypatch, capsys):
    from app.services.llm_client import LLMNotConfigured

    def boom(settings):
        raise LLMNotConfigured("The AI assistant isn't set up.")

    monkeypatch.setattr(runner, "build_llm_client", boom)
    assert main(["--datasets", "sales", "--limit", "1", "--yes"]) == 1
    assert "isn't set up" in capsys.readouterr().out


def test_declining_the_cost_confirmation_runs_nothing(results_dir, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert main(["--datasets", "sales", "--limit", "2"]) == 1
    assert not list(results_dir.glob("*.jsonl")) and "uses your API quota" in capsys.readouterr().out
