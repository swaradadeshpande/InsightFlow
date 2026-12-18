import json
from datetime import datetime, timedelta, timezone

import pytest

from app.api.deps import get_llm
from app.core.config import settings
from app.core import database
from app.main import app
from app.models.chat import ChatExchange
from app.services.llm_client import LLMClient, LLMError
from app.services.progress import progress_broker
from app.services.question_job import mark_orphaned_jobs_failed
from tests.conftest import make_user

CSV = b"region,sales\nNorth,100\nSouth,250\nEast,80\n"


class ScriptedLLM(LLMClient):
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, system, messages):
        self.calls.append([dict(m) for m in messages])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def run_sql(q):
    return json.dumps({"action": "run_sql", "sql": q})


def final(text, chart=None):
    return json.dumps({"action": "answer", "answer": text, "chart": chart})


@pytest.fixture()
def dataset_id(client, auth_headers):
    return client.post("/api/datasets", headers=auth_headers, files={"file": ("sales.csv", CSV)}).json()["id"]


def use_llm(replies):
    llm = ScriptedLLM(replies)
    app.dependency_overrides[get_llm] = lambda: llm
    return llm


def ask(client, headers, dataset_id, question="Which region sold the most?"):
    return client.post(f"/api/datasets/{dataset_id}/ask", headers=headers, json={"question": question})


BAR = {"type": "bar", "x": "region", "y": "sales", "title": "Sales by region"}


# ---- asking is a background job --------------------------------------------------------------
def test_ask_returns_202_with_a_running_question_and_the_result_is_fetched_later(client, auth_headers, dataset_id):
    use_llm([run_sql("SELECT region, sales FROM data ORDER BY sales DESC"), final("South sold the most.", BAR)])
    res = ask(client, auth_headers, dataset_id)
    assert res.status_code == 202
    started = res.json()
    assert started["status"] == "running" and started["answer"] is None and started["rows"] == []

    done = client.get(f"/api/exchanges/{started['id']}", headers=auth_headers).json()
    assert done["status"] == "answered" and done["grounded"] is True
    assert done["answer"] == "South sold the most."
    assert done["sql"].startswith("SELECT region") and done["columns"] == ["region", "sales"]
    assert done["rows"][0] == ["South", 250]
    assert done["chart"]["type"] == "bar" and done["chart"]["spec"]["title"]["text"] == "Sales by region"
    assert done["finished_at"] is not None and done["error"] is None


def test_a_chart_the_ai_asks_for_that_cannot_be_drawn_is_skipped_with_a_note(client, auth_headers, dataset_id):
    use_llm([run_sql("SELECT region, sales FROM data"), final("ok", {"type": "bar", "x": "nope", "y": "sales"})])
    done = client.get(f"/api/exchanges/{ask(client, auth_headers, dataset_id).json()['id']}", headers=auth_headers).json()
    assert done["status"] == "answered" and done["chart"] is None
    assert any(s["type"] == "chart" and s["detail"].startswith("No chart") for s in done["steps"])


def test_no_chart_when_the_ai_does_not_ask_for_one(client, auth_headers, dataset_id):
    use_llm([run_sql("SELECT count(*) AS n FROM data"), final("3 rows.")])
    done = client.get(f"/api/exchanges/{ask(client, auth_headers, dataset_id).json()['id']}", headers=auth_headers).json()
    assert done["chart"] is None and not any(s["type"] == "chart" for s in done["steps"])


def test_provider_problems_are_saved_as_an_error_not_an_http_failure(client, auth_headers, dataset_id):
    use_llm([LLMError("The AI provider rejected the API key. Check LLM_API_KEY in backend/.env.")])
    done = client.get(f"/api/exchanges/{ask(client, auth_headers, dataset_id).json()['id']}", headers=auth_headers).json()
    assert done["status"] == "failed" and "API key" in done["error"] and done["answer"] is None


def test_unexpected_crashes_show_a_generic_message_and_no_internals(client, auth_headers, dataset_id):
    class Exploding(LLMClient):
        def complete(self, system, messages):
            raise RuntimeError("secret internal detail /home/x/y.py")

    app.dependency_overrides[get_llm] = lambda: Exploding()
    done = client.get(f"/api/exchanges/{ask(client, auth_headers, dataset_id).json()['id']}", headers=auth_headers).json()
    assert done["status"] == "failed" and "secret internal detail" not in json.dumps(done)
    assert "Something went wrong" in done["error"]


def test_agent_giving_up_is_a_failed_answer_without_an_error(client, auth_headers, dataset_id):
    use_llm([run_sql("SELECT nope FROM data")] * 10)
    done = client.get(f"/api/exchanges/{ask(client, auth_headers, dataset_id).json()['id']}", headers=auth_headers).json()
    assert done["status"] == "failed" and done["error"] is None and "couldn't get a working answer" in done["answer"]


def test_not_configured_gives_503_and_creates_nothing(client, auth_headers, dataset_id, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "")
    assert ask(client, auth_headers, dataset_id).status_code == 503
    assert client.get(f"/api/datasets/{dataset_id}/chat", headers=auth_headers).json() == []


# ---- chat history -----------------------------------------------------------------------------
def test_history_is_saved_in_order_and_survives(client, auth_headers, dataset_id):
    use_llm([final("one"), final("two"), final("three")])
    for q in ("First question", "Second question", "Third question"):
        ask(client, auth_headers, dataset_id, q)
    chat = client.get(f"/api/datasets/{dataset_id}/chat", headers=auth_headers).json()
    assert [e["question"] for e in chat] == ["First question", "Second question", "Third question"]
    assert [e["answer"] for e in chat] == ["one", "two", "three"]


def test_history_list_is_limited_to_the_most_recent(client, auth_headers, dataset_id, monkeypatch):
    monkeypatch.setattr(settings, "chat_list_limit", 2)
    use_llm([final("a"), final("b"), final("c")])
    for q in ("Question one", "Question two", "Question three"):
        ask(client, auth_headers, dataset_id, q)
    chat = client.get(f"/api/datasets/{dataset_id}/chat", headers=auth_headers).json()
    assert [e["question"] for e in chat] == ["Question two", "Question three"]


def test_follow_up_questions_get_earlier_questions_as_context(client, auth_headers, dataset_id):
    llm = use_llm([run_sql("SELECT sum(sales) FROM data"), final("Total is 430."), final("North is 100.")])
    ask(client, auth_headers, dataset_id, "What are total sales?")
    ask(client, auth_headers, dataset_id, "And for North only?")
    second_prompt = llm.calls[2][0]["content"]
    assert "EARLIER IN THIS CHAT" in second_prompt and "What are total sales?" in second_prompt
    assert "SELECT sum(sales) FROM data" in second_prompt and "Total is 430." in second_prompt
    assert "EARLIER IN THIS CHAT" not in llm.calls[0][0]["content"]  # the first question has no history


def test_failed_questions_are_not_used_as_context(client, auth_headers, dataset_id):
    llm = use_llm([LLMError("down"), final("fine")])
    ask(client, auth_headers, dataset_id, "This one fails")
    ask(client, auth_headers, dataset_id, "This one works")
    assert "EARLIER IN THIS CHAT" not in llm.calls[1][0]["content"]


def test_clear_chat_removes_history_and_memory(client, auth_headers, dataset_id):
    use_llm([final("x"), final("y")])
    ask(client, auth_headers, dataset_id, "Something here")
    assert client.delete(f"/api/datasets/{dataset_id}/chat", headers=auth_headers).status_code == 204
    assert client.get(f"/api/datasets/{dataset_id}/chat", headers=auth_headers).json() == []


def test_deleting_a_dataset_deletes_its_chat(client, auth_headers, dataset_id):
    use_llm([final("x")])
    exchange_id = ask(client, auth_headers, dataset_id, "Something here").json()["id"]
    client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers)
    assert client.get(f"/api/exchanges/{exchange_id}", headers=auth_headers).status_code == 404


# ---- access control & validation ---------------------------------------------------------------
def test_everything_requires_login_and_ownership(client, auth_headers, dataset_id):
    use_llm([final("x")])
    exchange_id = ask(client, auth_headers, dataset_id, "Something here").json()["id"]
    other = make_user(client, email="other@example.com")
    for method, url in [
        ("post", f"/api/datasets/{dataset_id}/ask"),
        ("get", f"/api/datasets/{dataset_id}/chat"),
        ("delete", f"/api/datasets/{dataset_id}/chat"),
        ("get", f"/api/exchanges/{exchange_id}"),
        ("get", f"/api/exchanges/{exchange_id}/events"),
    ]:
        kwargs = {"json": {"question": "Hello there"}} if method == "post" else {}
        assert getattr(client, method)(url, **kwargs).status_code == 401, url
        assert getattr(client, method)(url, headers=other, **kwargs).status_code == 404, url


@pytest.mark.parametrize("question", ["", "hi", "x" * 501])
def test_question_length_is_validated(client, auth_headers, dataset_id, question):
    use_llm([])
    assert ask(client, auth_headers, dataset_id, question).status_code == 422


def test_only_one_question_at_a_time_per_dataset(client, auth_headers, dataset_id):
    db = database.SessionLocal()
    db.add(ChatExchange(owner_id=1, dataset_id=dataset_id, question="Still running", columns=[], rows=[], steps=[],
                        grounded=False, truncated=False, failures=0))
    db.commit()
    db.close()
    use_llm([final("x")])
    res = ask(client, auth_headers, dataset_id)
    assert res.status_code == 409 and "already being answered" in res.json()["detail"]


def test_a_question_stuck_for_minutes_does_not_block_new_ones(client, auth_headers, dataset_id):
    db = database.SessionLocal()
    old = ChatExchange(owner_id=1, dataset_id=dataset_id, question="Ancient", columns=[], rows=[], steps=[],
                       grounded=False, truncated=False, failures=0,
                       created_at=datetime.now(timezone.utc) - timedelta(minutes=10))
    db.add(old)
    db.commit()
    old_id = old.id
    db.close()
    use_llm([final("fine")])
    assert ask(client, auth_headers, dataset_id).status_code == 202
    stale = client.get(f"/api/exchanges/{old_id}", headers=auth_headers).json()
    assert stale["status"] == "failed" and "timed out" in stale["error"]


def test_questions_left_running_by_a_restart_are_marked_failed(client, auth_headers, dataset_id):
    db = database.SessionLocal()
    stuck = ChatExchange(owner_id=1, dataset_id=dataset_id, question="Lost in a restart", columns=[], rows=[], steps=[],
                         grounded=False, truncated=False, failures=0)
    db.add(stuck)
    db.commit()
    stuck_id = stuck.id
    db.close()
    assert mark_orphaned_jobs_failed() == 1
    after = client.get(f"/api/exchanges/{stuck_id}", headers=auth_headers).json()
    assert after["status"] == "failed" and "restarted" in after["error"]
    assert mark_orphaned_jobs_failed() == 0


# ---- live progress over SSE ----------------------------------------------------------------------
def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if not lines:
            continue
        name = next(l[7:] for l in lines if l.startswith("event: "))
        data = json.loads(next(l[6:] for l in lines if l.startswith("data: ")))
        events.append((name, data))
    return events


def stream_events(client, headers, exchange_id):
    with client.stream("GET", f"/api/exchanges/{exchange_id}/events", headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return parse_sse("".join(response.iter_text()))


def test_events_stream_progress_then_the_finished_question(client, auth_headers, dataset_id):
    use_llm([run_sql("SELECT region, sales FROM data"), final("Done.", BAR)])
    exchange_id = ask(client, auth_headers, dataset_id).json()["id"]
    events = stream_events(client, auth_headers, exchange_id)

    stages = [d["stage"] for name, d in events if name == "progress"]
    assert stages == ["profiling", "writing_query", "running_query", "query_done", "reviewing", "drawing_chart"]
    assert all(d["message"] for name, d in events if name == "progress")
    name, done = events[-1]
    assert name == "done" and done["status"] == "answered" and done["chart"]["type"] == "bar"
    assert done["answer"] == "Done."


def test_connecting_late_replays_the_same_events(client, auth_headers, dataset_id):
    use_llm([final("x")])
    exchange_id = ask(client, auth_headers, dataset_id).json()["id"]
    assert stream_events(client, auth_headers, exchange_id) == stream_events(client, auth_headers, exchange_id)


def test_events_for_a_question_the_server_no_longer_remembers_still_end_with_done(client, auth_headers, dataset_id):
    use_llm([final("x")])
    exchange_id = ask(client, auth_headers, dataset_id).json()["id"]
    progress_broker.clear()  # like a restart: the server forgot the live events
    events = stream_events(client, auth_headers, exchange_id)
    assert [name for name, _ in events] == ["done"] and events[0][1]["answer"] == "x"


def test_failed_jobs_also_end_with_done(client, auth_headers, dataset_id):
    use_llm([LLMError("The AI provider is overloaded.")])
    events = stream_events(client, auth_headers, ask(client, auth_headers, dataset_id).json()["id"])
    assert events[-1][0] == "done" and events[-1][1]["status"] == "failed"
