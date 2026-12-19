import json

import pytest

from app.api.deps import get_llm, get_llm_or_none
from app.core import database
from app.core.config import settings
from app.main import app
from app.models.chat import ChatExchange
from app.models.dataset import Dataset
from app.services.llm_client import LLMClient, LLMError
from app.services.question_job import mark_orphaned_jobs_failed
from tests.conftest import make_user
from tests.test_chat_api import parse_sse, stream_events  # noqa: F401  (reused helpers)

DIRTY = (b"id,region,amount\n1,North,100\n2,north ,120\n3,South,N/A\n4,South,90\n5,East,95\n6,West,101\n"
         b"7,North,99\n8,South,98\n9,East,97\n10,West,96\n11,West,103\n11,West,103\n")
CLEAN = b"id,region,sales\n" + b"\n".join(f"{i},{['N', 'S', 'E'][i % 3]},{100 + (i * 7) % 23}".encode() for i in range(1, 25)) + b"\n"


class ScriptedLLM(LLMClient):
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def complete(self, system, messages):
        self.calls.append([dict(m) for m in messages])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def use_llm(replies):
    llm = ScriptedLLM(replies)
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_llm_or_none] = lambda: llm
    return llm


def no_llm():
    app.dependency_overrides[get_llm_or_none] = lambda: None


def upload(client, headers, data=CLEAN, name="d.csv"):
    return client.post("/api/datasets", headers=headers, files={"file": (name, data)}).json()


def run_sql(q):
    return json.dumps({"action": "run_sql", "sql": q})


def answer(text):
    return json.dumps({"action": "answer", "answer": text})


# ---- data health ---------------------------------------------------------------------------------
def test_upload_includes_a_health_report(client, auth_headers):
    body = upload(client, auth_headers, DIRTY)
    health = body["health"]
    kinds = {(i["type"], i["column"]) for i in health["issues"]}
    assert ("duplicate_rows", None) in kinds and ("placeholder_values", "amount") in kinds and ("inconsistent_text", "region") in kinds
    assert health["status"] == "attention" and health["summary"]["total"] == len(health["issues"])


def test_clean_upload_is_clean(client, auth_headers):
    health = upload(client, auth_headers)["health"]
    assert health["status"] == "clean" and health["issues"] == []


def test_health_endpoint_returns_the_stored_report_and_requires_ownership(client, auth_headers):
    dataset = upload(client, auth_headers, DIRTY)
    res = client.get(f"/api/datasets/{dataset['id']}/health", headers=auth_headers)
    assert res.status_code == 200 and res.json() == dataset["health"]
    other = make_user(client, email="other@example.com")
    assert client.get(f"/api/datasets/{dataset['id']}/health", headers=other).status_code == 404
    assert client.get(f"/api/datasets/{dataset['id']}/health").status_code == 401


def test_older_datasets_get_their_report_computed_on_first_request(client, auth_headers):
    dataset = upload(client, auth_headers, DIRTY)
    db = database.SessionLocal()
    db.get(Dataset, dataset["id"]).health = None  # like a dataset uploaded before Phase 4
    db.commit()
    db.close()
    report = client.get(f"/api/datasets/{dataset['id']}/health", headers=auth_headers).json()
    assert report["status"] == "attention"
    db = database.SessionLocal()
    assert db.get(Dataset, dataset["id"]).health["status"] == "attention"  # and it was saved
    db.close()


def test_an_unavailable_report_is_retried(client, auth_headers):
    dataset = upload(client, auth_headers)
    db = database.SessionLocal()
    db.get(Dataset, dataset["id"]).health = {"status": "unavailable", "issues": []}
    db.commit()
    db.close()
    assert client.get(f"/api/datasets/{dataset['id']}/health", headers=auth_headers).json()["status"] == "clean"


def test_a_failing_health_check_never_blocks_an_upload(client, auth_headers, monkeypatch):
    from app.api.routes import datasets as routes

    def boom(path):
        from app.services.health import unavailable_report
        return unavailable_report("The health check could not run.")

    monkeypatch.setattr(routes, "compute_health_safely", boom)
    body = upload(client, auth_headers)
    assert body["row_count"] == 24 and body["health"]["status"] == "unavailable"


def test_the_ai_is_told_about_known_data_issues(client, auth_headers):
    dataset = upload(client, auth_headers, DIRTY)
    llm = use_llm([answer("fine")])
    client.post(f"/api/datasets/{dataset['id']}/ask", headers=auth_headers, json={"question": "What is the total amount?"})
    prompt = llm.calls[0][0]["content"]
    assert "KNOWN DATA ISSUES" in prompt and 'TRY_CAST("amount" AS DOUBLE)' in prompt and 'lower(trim("region"))' in prompt


def test_clean_data_adds_no_issue_section_to_the_prompt(client, auth_headers):
    dataset = upload(client, auth_headers)
    llm = use_llm([answer("fine")])
    client.post(f"/api/datasets/{dataset['id']}/ask", headers=auth_headers, json={"question": "What is the total sales?"})
    assert "KNOWN DATA ISSUES" not in llm.calls[0][0]["content"]


# ---- starter questions ---------------------------------------------------------------------------------
AI_QUESTIONS = json.dumps({"questions": ["Which region has the highest total sales?", "What is the average sales per region?",
                                         "How many orders are there in each region?", "Show total sales by region as a bar chart."]})


def starters(client, headers, dataset_id, method="get", suffix=""):
    return getattr(client, method)(f"/api/datasets/{dataset_id}/starter-questions{suffix}", headers=headers)


def test_ai_starters_are_generated_once_and_then_reused(client, auth_headers):
    dataset = upload(client, auth_headers)
    llm = use_llm([AI_QUESTIONS])
    first = starters(client, auth_headers, dataset["id"]).json()
    assert first["source"] == "ai" and first["notice"] is None and len(first["questions"]) == 4
    assert starters(client, auth_headers, dataset["id"]).json() == first
    assert len(llm.calls) == 1  # the second request cost nothing


def test_without_an_ai_the_starters_are_basic_and_say_so(client, auth_headers):
    dataset = upload(client, auth_headers)
    no_llm()
    body = starters(client, auth_headers, dataset["id"]).json()
    assert body["source"] == "basic" and body["notice"] is None and body["questions"][0] == "How many rows are in this dataset?"


def test_basic_starters_are_upgraded_once_the_ai_becomes_available(client, auth_headers):
    dataset = upload(client, auth_headers)
    no_llm()
    assert starters(client, auth_headers, dataset["id"]).json()["source"] == "basic"
    use_llm([AI_QUESTIONS])
    assert starters(client, auth_headers, dataset["id"]).json()["source"] == "ai"


def test_when_the_ai_fails_basic_starters_are_shown_with_a_notice_and_not_retried_every_time(client, auth_headers):
    dataset = upload(client, auth_headers)
    llm = use_llm([LLMError("overloaded")])
    body = starters(client, auth_headers, dataset["id"]).json()
    assert body["source"] == "basic" and "couldn't suggest" in body["notice"]
    starters(client, auth_headers, dataset["id"])
    assert len(llm.calls) == 1


def test_unusable_ai_output_falls_back_to_basic(client, auth_headers):
    dataset = upload(client, auth_headers)
    use_llm(["I'd suggest looking at the data!"])
    assert starters(client, auth_headers, dataset["id"]).json()["source"] == "basic"


def test_refresh_asks_the_ai_again(client, auth_headers):
    dataset = upload(client, auth_headers)
    llm = use_llm([AI_QUESTIONS, json.dumps({"questions": ["What is the total sales for every region?", "Which segment has the most orders?", "How do sales vary by region?"]})])
    starters(client, auth_headers, dataset["id"])
    body = starters(client, auth_headers, dataset["id"], "post", "/refresh").json()
    assert body["questions"][0] == "What is the total sales for every region?" and len(llm.calls) == 2


def test_starters_require_login_and_ownership(client, auth_headers):
    dataset = upload(client, auth_headers)
    no_llm()
    other = make_user(client, email="other@example.com")
    assert starters(client, other, dataset["id"]).status_code == 404
    assert starters(client, other, dataset["id"], "post", "/refresh").status_code == 404
    assert client.get(f"/api/datasets/{dataset['id']}/starter-questions").status_code == 401


# ---- verify -----------------------------------------------------------------------------------------------
def ask_and_get(client, headers, dataset_id, replies, question="What are the total sales?"):
    llm = use_llm(replies)
    res = client.post(f"/api/datasets/{dataset_id}/ask", headers=headers, json={"question": question})
    return client.get(f"/api/exchanges/{res.json()['id']}", headers=headers).json(), llm


def verify(client, headers, exchange_id):
    return client.post(f"/api/exchanges/{exchange_id}/verify", headers=headers)


def test_verify_match_is_saved_with_both_queries(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT SUM(sales) AS total FROM data"), answer("Total is 2,500.")])
    llm.replies = [json.dumps({"sql": "SELECT SUM(s) FROM (SELECT sales AS s FROM data)"})]

    res = verify(client, auth_headers, done["id"])
    assert res.status_code == 202 and res.json()["verification"]["status"] == "running"
    final = client.get(f"/api/exchanges/{done['id']}", headers=auth_headers).json()
    v = final["verification"]
    assert v["status"] == "match" and v["summary"] == "Both methods gave the same result."
    assert v["sql"].startswith("SELECT SUM(s)") and v["rows"] == final["rows"] and "same AI model" in v["note"]
    assert final["answer"] == done["answer"] and final["status"] == "answered"  # the answer itself is untouched
    assert final["verification"]["finished_at"]


def test_verify_difference_is_reported_not_hidden(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24 rows.")])
    llm.replies = [json.dumps({"sql": "SELECT COUNT(*) FROM data WHERE sales > 105"})]
    verify(client, auth_headers, done["id"])
    v = client.get(f"/api/exchanges/{done['id']}", headers=auth_headers).json()["verification"]
    assert v["status"] == "differs" and "disagree" in v["summary"]


def test_verify_is_saved_in_the_chat_history(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    llm.replies = [json.dumps({"sql": "SELECT COUNT(*) FROM data"})]
    verify(client, auth_headers, done["id"])
    chat = client.get(f"/api/datasets/{dataset['id']}/chat", headers=auth_headers).json()
    assert chat[0]["verification"]["status"] == "match"


def test_verify_failure_is_saved_as_failed_not_as_a_pass(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    llm.replies = [LLMError("The AI provider is overloaded.")]
    verify(client, auth_headers, done["id"])
    v = client.get(f"/api/exchanges/{done['id']}", headers=auth_headers).json()["verification"]
    assert v["status"] == "failed" and "overloaded" in v["summary"]


def test_only_answers_backed_by_a_query_can_be_verified(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, _ = ask_and_get(client, auth_headers, dataset["id"], [answer("The table has no weather data.")])
    res = verify(client, auth_headers, done["id"])
    assert res.status_code == 400 and "nothing to verify" in res.json()["detail"]


def test_failed_questions_cannot_be_verified(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, _ = ask_and_get(client, auth_headers, dataset["id"], [LLMError("down")])
    assert verify(client, auth_headers, done["id"]).status_code == 400


def test_verify_requires_login_ownership_and_a_configured_ai(client, auth_headers, monkeypatch):
    dataset = upload(client, auth_headers)
    done, _ = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    other = make_user(client, email="other@example.com")
    assert client.post(f"/api/exchanges/{done['id']}/verify").status_code == 401
    assert verify(client, other, done["id"]).status_code == 404
    app.dependency_overrides.pop(get_llm, None)
    monkeypatch.setattr(settings, "llm_provider", "")
    assert verify(client, auth_headers, done["id"]).status_code == 503


def test_only_one_check_at_a_time_per_answer(client, auth_headers):
    from datetime import datetime, timezone
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    db = database.SessionLocal()
    row = db.get(ChatExchange, done["id"])
    row.verification = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}
    row.verification_status = "running"
    db.commit()
    db.close()
    assert verify(client, auth_headers, done["id"]).status_code == 409


def test_a_check_left_running_by_a_restart_is_marked_failed(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, _ = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    db = database.SessionLocal()
    row = db.get(ChatExchange, done["id"])
    row.verification, row.verification_status = {"status": "running", "started_at": "2020-01-01T00:00:00+00:00"}, "running"
    db.commit()
    db.close()
    assert mark_orphaned_jobs_failed() == 1
    v = client.get(f"/api/exchanges/{done['id']}", headers=auth_headers).json()["verification"]
    assert v["status"] == "failed" and "restarted" in v["summary"]


def test_a_stale_running_check_does_not_block_a_new_one(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    db = database.SessionLocal()
    row = db.get(ChatExchange, done["id"])
    row.verification, row.verification_status = {"status": "running", "started_at": "2020-01-01T00:00:00+00:00"}, "running"
    db.commit()
    db.close()
    llm.replies = [json.dumps({"sql": "SELECT COUNT(*) FROM data"})]
    assert verify(client, auth_headers, done["id"]).status_code == 202


def test_verification_progress_streams_then_ends_with_the_result(client, auth_headers):
    dataset = upload(client, auth_headers)
    done, llm = ask_and_get(client, auth_headers, dataset["id"], [run_sql("SELECT COUNT(*) FROM data"), answer("24.")])
    llm.replies = [json.dumps({"sql": "SELECT COUNT(*) FROM data"})]
    verify(client, auth_headers, done["id"])
    events = stream_events(client, auth_headers, done["id"])
    assert [d["stage"] for n, d in events if n == "progress"] == ["profiling", "verifying", "running_query", "comparing"]
    assert events[-1][0] == "done" and events[-1][1]["verification"]["status"] == "match"
