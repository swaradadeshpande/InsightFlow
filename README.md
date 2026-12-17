# InsightFlow

An AI data analyst: upload a spreadsheet, ask questions in plain English, and see the answer together with the SQL
and the result table that produced it.

**Current status: Phase 2 of 5.** Accounts, uploads, data profiling and AI question-answering work. Charts, saved
chat history, live progress updates, the data health check, "verify" mode and the accuracy benchmark are **not built yet**.

## What works

| Feature | Status |
|---|---|
| Register / log in (argon2, JWT) | Working |
| Upload `.csv` / `.xlsx`, profile, preview, delete | Working |
| Ask a question, get an answer + the SQL + the result table | Working (needs your own API key, see below) |
| Agent retries when its SQL fails or looks wrong (up to 3 retries) | Working |
| SQL safety checks and a locked-down query engine | Working |
| Charts, chat history saved in the database, live progress streaming | **Not built (Phase 3)** |
| Data health check, verify mode, starter questions | **Not built (Phase 4)** |
| Evaluation benchmark (accuracy score) | **Not built (Phase 5)** |
| Remembering earlier questions (follow-ups like "and for Pune?") | **Not built** |
| Email verification, password reset | **Not built** |

## Setup on Windows (PowerShell)

You need: Python 3.11+, Node.js 18+, PostgreSQL running on port 5432.

```powershell
# 1. Create the database (skip if you already did this in Phase 1)
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE insightflow;"

# 2. Backend
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env        # then edit .env, see below
alembic upgrade head               # no new migration in Phase 2, safe to re-run
uvicorn app.main:app --reload --port 8000

# 3. Frontend (second PowerShell window)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. API docs: http://localhost:8000/docs.

If you are upgrading from Phase 1: copy your old `backend\.env` into the new project folder, run `pip install -r requirements.txt` again,
and add the three `LLM_` lines below. No database changes are needed.

### Turning on the AI assistant

Without this, everything except asking questions works. In `backend\.env` set:

```
LLM_PROVIDER=anthropic        # or: gemini
LLM_API_KEY=your-key-here
LLM_MODEL=a-model-name        # check the provider's docs for current names; a small, cheap model is plenty
```

Restart the backend afterwards. Never commit `.env` or share the key; it is already in `.gitignore`.
Model names change often, which is why there is no default. Docs:
https://docs.claude.com/en/docs/about-claude/models and https://ai.google.dev/gemini-api/docs/models

### Run the tests

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m pytest
```

The tests never call a real AI service, so they are free and need no key.

## How a question is answered

```
question -> agent loop -> AI writes SQL -> validator -> locked-down DuckDB -> result -> AI explains
               ^                                |             |
               +---- error / rejected / suspicious: tell the AI what went wrong, let it retry
```

1. The AI is given a **description** of your table (column names and types, a summary per column, the first 5 rows).
   It never receives the whole dataset.
2. It replies with one JSON message: either `run_sql` or `answer`. The loop is written by hand in `services/agent.py`
   (no LangChain), so every step is visible.
3. **Layer 1, the validator** (`services/sql_validator.py`): the SQL is parsed. Only one read-only `SELECT` over the table
   `data` is allowed. File-reading functions, other tables, multiple statements and anything that changes data are rejected.
4. **Layer 2, the query engine** (`services/query_engine.py`): each question gets a fresh in-memory DuckDB database with a
   private copy of your data. Before any AI-written SQL runs, file and network access is switched off and the settings
   are locked. Queries also have a time limit (15 s) and a row limit (500).
5. If the SQL fails, is rejected, or returns nothing, the AI is told why and tries again, up to 3 retries and 8 AI calls
   per question. Then it stops and says so.
6. What the AI is shown from a query result is capped at 20 rows (`LLM_RESULT_ROWS`). You always see the full result table
   (up to 500 rows) and the exact SQL.

Answers are labelled in the UI: "Based on a query that ran", "No calculation was run", or "Could not finish".

## Known limitations

- **Provider testing status:** Gemini has been used successfully with a real key (one user test, with `gemini-3.5-flash-lite`). The Anthropic client has only been tested against a fake HTTP server written from the public API docs, not the live service.
- **Providers sometimes say "too busy" (HTTP 429/5xx).** The backend waits and retries up to 3 times in total before showing an error. If it still fails, use the "Ask again" button or wait a minute.
- **The AI can be wrong.** It can write a query that runs fine but answers a different question. It is told to use only
  numbers from results, but nothing yet checks its wording against the data. "Verify mode" (Phase 4) is meant to help.
- **Query results (up to 20 rows) and 5 sample rows are sent to the AI provider.** Don't upload data you are not allowed to
  share with that provider.
- **No memory between questions.** Each question stands alone, and answers disappear when you leave the page.
- **Asking is slow and blocking:** the request waits for the whole answer (often 10 to 30 s). Phase 3 adds progress streaming.
- **The profile page and the AI use different tools.** The column profile on the dataset page is made with pandas, but the AI's
  description comes from DuckDB. They can disagree on types (for example an ID like `001` is a number in the profile but text in
  SQL). The AI's view is the one that matches the SQL.
- **The locked-down engine is not a container.** It is an in-memory database with outside access disabled, which is
  strong for this purpose but not the same as running code in Docker.
- **No rate limiting or usage caps per user.** Every question costs API credits (at most 8 AI calls). Keep your key private and,
  if you ever host this, add limits first.
- **Excel: first sheet only.** Only ISO dates are detected in the profile. The whole file is read into memory.
- Login token lives in `localStorage`. Tests use SQLite (the main flow was also run once against real PostgreSQL).
