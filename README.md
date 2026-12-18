# InsightFlow

An AI data analyst: upload a spreadsheet, ask questions in plain English, and get the answer together with the SQL,
the result table and (when it helps) a chart. Questions are answered in the background with live progress, and every
chat is saved.

**Current status: Phase 3 of 5.** Not built yet: data health check, verify mode, suggested starter questions,
saving a chat as a re-runnable report (Phase 4), and the accuracy benchmark (Phase 5).

## What works

| Feature | Status |
|---|---|
| Register / log in (argon2, JWT) | Working |
| Upload `.csv` / `.xlsx`, profile, preview, delete | Working |
| Ask a question: answer + SQL + result table | Working (needs your own API key) |
| Agent retries when its SQL fails or looks wrong | Working |
| SQL safety checks and a locked-down query engine | Working |
| Charts: bar, line, scatter, pie | Working |
| Questions run as background jobs with live progress (SSE) | Working |
| Chat history saved in the database; follow-up questions | Working |
| Data health check, verify mode, starter questions, reports | **Not built (Phase 4)** |
| Accuracy benchmark | **Not built (Phase 5)** |
| Email verification, password reset | **Not built** |

## Setup on Windows (PowerShell)

You need: Python 3.11+, Node.js 18+, PostgreSQL running on port 5432.

```powershell
# 1. Create the database (skip if you already did this)
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE insightflow;"

# 2. Backend
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env        # then edit .env, see below
alembic upgrade head               # Phase 3 adds a table: this step is REQUIRED when upgrading
uvicorn app.main:app --reload --port 8000

# 3. Frontend (second PowerShell window)
cd frontend
npm install                        # Phase 3 adds the chart library: run this again when upgrading
npm run dev
```

Open http://localhost:5173. API docs: http://localhost:8000/docs.

**Run ONE backend process** (no `--workers 2`): live progress is kept in that process's memory.

### Turning on the AI assistant

In `backend\.env`:

```
LLM_PROVIDER=gemini           # or: anthropic
LLM_API_KEY=your-key-here
LLM_MODEL=a-model-name        # check the provider's docs for current names
```

Restart the backend afterwards. Never commit `.env` or share the key.
Docs: https://docs.claude.com/en/docs/about-claude/models and https://ai.google.dev/gemini-api/docs/models

Optional tuning (defaults shown): `LLM_TIMEOUT_SECONDS=60`, `AGENT_MAX_RETRIES=3`, `AGENT_MAX_STEPS=8`, `LLM_RESULT_ROWS=20`,
`QUERY_TIMEOUT_SECONDS=15`, `QUERY_MAX_ROWS=500`, `QUERY_MEMORY_LIMIT=512MB`, `JOB_WORKERS=4`, `CHAT_MEMORY_EXCHANGES=5`, `CHAT_LIST_LIMIT=20`.

### Run the tests

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m pytest
```

The tests never call a real AI service, so they are free and need no key.

## How a question is answered

```
POST /ask  ->  returns at once (202) with a "running" question
                 |
                 +--> background job:  describe data -> AI writes SQL -> validator -> locked-down DuckDB
                 |                         ^                                  |
                 |                         +---- error / rejected / suspicious: tell the AI, retry
                 |                     -> AI explains (+ optionally asks for a chart) -> chart built -> saved
                 |
browser  <-- live progress (Server-Sent Events) <-- progress events from the job
```

1. The AI is given a **description** of your table (names, types, summaries, first 5 rows) and, for follow-ups, the text of
   your last few questions, their SQL and answers. It never receives the whole dataset.
2. It replies with one JSON message: `run_sql` or `answer`. The loop is written by hand in `services/agent.py`.
3. **Layer 1, the validator** (`sql_validator.py`): only one read-only `SELECT` over the table `data` is allowed.
4. **Layer 2, the query engine** (`query_engine.py`): a fresh in-memory DuckDB per question, with file/network access switched
   off and settings locked, plus a time limit (15 s) and a row limit (500).
5. If SQL fails or looks wrong, the AI is told why and retries (up to 3 retries, 8 AI calls per question).
6. **Charts:** the AI only says *what* to draw (type + which columns). `services/charts.py` validates that and builds the
   Vega-Lite specification itself from the real result rows, so the AI cannot invent or misquote data points. The spec contains
   inline data only: no URLs, no expressions. The browser draws it with `vega-embed`, loaded only when a chart appears.
7. The finished question (answer, SQL, rows, chart, steps) is saved in the `chat_exchanges` table. That row is both the chat
   history and the record of the background job.
8. Progress: `GET /api/exchanges/{id}/events` streams `progress` events and then one `done` event. If the stream drops, the
   page falls back to checking every 2 seconds. If you reload the page mid-question, it reconnects.

Answers are labelled in the UI: "Based on a query that ran", "No calculation was run", or "Could not finish".

## Known limitations

- **Charts were checked, but not seen by me in a browser.** Every chart type was rendered headlessly through the real Vega engine
  during development, but I haven't looked at them in Chrome, so spacing and colours are untested.
- **Only bar, line, scatter and pie charts**, always from the *last* query's result. No histograms (they need every raw row, and
  results are capped at 500 rows). If a result was cut off, the chart says so.
- **Jobs live in the server process.** If the server restarts mid-question, that question is marked failed on the next start.
  Moving to Celery/Redis later means moving the progress broker too (`services/progress.py`).
- **One question at a time per dataset**, and up to 4 questions at once across the whole server (`JOB_WORKERS`).
- **Saved chats contain query results.** Up to 500 rows of each result are stored in your PostgreSQL database, as JSON.
  "Clear chat" or deleting the dataset removes them.
- **The AI remembers its own earlier answers**, so a wrong answer can mislead a follow-up. Use "Clear chat" to start fresh.
- **The AI can be wrong.** It can write a query that runs but answers a different question. Verify mode (Phase 4) is meant to help.
- **Data leaves your machine:** the description (5 sample rows), up to 20 rows of each query result, and recent questions and
  answers go to the AI provider. Don't upload data you aren't allowed to share with them.
- **Provider testing status:** Gemini has been used with a real key. The Anthropic client has only been tested against a fake server.
- **Providers sometimes say "too busy" (429/5xx).** The backend retries up to 3 times in total, then shows an error with an "Ask again" button.
- **The profile page and the AI use different tools** (pandas vs DuckDB) and can disagree on types, e.g. an ID like `001`.
- **The locked-down engine is not a container.** No per-user usage caps or rate limiting. Excel: first sheet only.
  Login token lives in `localStorage`. Tests use SQLite (the main flow was also run on real PostgreSQL).
