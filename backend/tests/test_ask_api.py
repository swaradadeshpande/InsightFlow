import json

import pytest

from app.api.deps import get_llm
from app.core.config import settings
from app.main import app
from app.services.llm_client import LLMClient, LLMError
from tests.conftest import make_user

CSV = b"region,sales\nNorth,100\nSouth,250\nEast,80\n"


class ScriptedLLM(LLMClient):
    def __init__(self, replies):
        self.replies = list(replies)

    def complete(self, system, messages):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture()
def dataset_id(client, auth_headers):
    res = client.post("/api/datasets", headers=auth_headers, files={"file": ("sales.csv", CSV)})
    return res.json()["id"]


def use_llm(replies):
    app.dependency_overrides[get_llm] = lambda: ScriptedLLM(replies)


def test_ask_returns_answer_sql_table_and_steps(client, auth_headers, dataset_id):
    use_llm([json.dumps({"action": "run_sql", "sql": 'SELECT region FROM data ORDER BY sales DESC LIMIT 1'}),
             json.dumps({"action": "answer", "answer": "South has the highest sales."})])
    res = client.post(f"/api/datasets/{dataset_id}/ask", headers=auth_headers, json={"question": "Which region sold the most?"})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "answered" and body["grounded"] is True
    assert body["answer"] == "South has the highest sales."
    assert body["sql"].startswith("SELECT region") and body["columns"] == ["region"] and body["rows"] == [["South"]]
    assert [s["type"] for s in body["steps"]] == ["query", "answer"]


def test_failed_answers_still_return_200_with_honest_status(client, auth_headers, dataset_id):
    use_llm([json.dumps({"action": "run_sql", "sql": "SELECT nope FROM data"})] * 10)
    res = client.post(f"/api/datasets/{dataset_id}/ask", headers=auth_headers, json={"question": "Something impossible"})
    assert res.status_code == 200 and res.json()["status"] == "failed" and res.json()["grounded"] is False


def test_provider_problems_become_502_with_a_readable_message(client, auth_headers, dataset_id):
    use_llm([LLMError("The AI provider rejected the API key. Check LLM_API_KEY in backend/.env.")])
    res = client.post(f"/api/datasets/{dataset_id}/ask", headers=auth_headers, json={"question": "Anything at all"})
    assert res.status_code == 502 and "API key" in res.json()["detail"]


def test_not_configured_gives_503_and_status_endpoint_says_so(client, auth_headers, dataset_id, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "")
    res = client.post(f"/api/datasets/{dataset_id}/ask", headers=auth_headers, json={"question": "Anything at all"})
    assert res.status_code == 503 and "LLM_API_KEY" in res.json()["detail"]
    assert client.get("/api/assistant/status", headers=auth_headers).json() == {"configured": False, "provider": None, "model": None}


def test_status_when_configured_never_exposes_the_key(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", "super-secret")
    monkeypatch.setattr(settings, "llm_model", "m1")
    res = client.get("/api/assistant/status", headers=auth_headers)
    assert res.json() == {"configured": True, "provider": "gemini", "model": "m1"}
    assert "super-secret" not in res.text


def test_ask_requires_login_and_ownership(client, auth_headers, dataset_id):
    use_llm([json.dumps({"action": "answer", "answer": "x"})])
    url = f"/api/datasets/{dataset_id}/ask"
    assert client.post(url, json={"question": "Hello there"}).status_code == 401
    other = make_user(client, email="other@example.com")
    assert client.post(url, headers=other, json={"question": "Hello there"}).status_code == 404


@pytest.mark.parametrize("question", ["", "hi", "x" * 501])
def test_question_length_is_validated(client, auth_headers, dataset_id, question):
    use_llm([])
    res = client.post(f"/api/datasets/{dataset_id}/ask", headers=auth_headers, json={"question": question})
    assert res.status_code == 422
