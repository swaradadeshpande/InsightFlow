# InsightFlow

An AI data analyst: upload a spreadsheet, see how healthy the data is, ask questions in plain English, and get the answer
together with the SQL, the result table and (when it helps) a chart. You can double-check any answer: a second query is
written and the two results are compared by code. Questions run in the background with live progress, and chats are saved.

**Current status: Phase 4 of 5.** Not built yet: the accuracy benchmark script, final tests and architecture write-up (Phase 5),
fixing data problems for you, and saving a chat as a re-runnable report.

## What works

| Feature | Status |
|---|---|
| Register / log in (argon2, JWT) | Working |
| Upload `.csv` / `.xlsx`, profile, preview, delete | Working |
| **Data health check on upload, with suggested fixes** | Working (suggestions only, nothing is changed) |
| Ask a question: answer + SQL + result table | Working (needs your own API key) |
| Agent retries when its SQL fails or looks wrong | Working |
| SQL safety checks and a locked-down query engine | Working |
| Charts: bar, line, scatter, pie | Working |
| Background jobs with live progress (SSE), chat history, follow-ups | Working |
| **Verify mode: answer worked out a second way and compared** | Working |
| **Suggested starter questions (AI, with a no-AI fallback)** | Working |
| Accuracy benchmark, final write-up | **Not built (Phase 5)** |
| Cleaning the data for you; saving a chat as a report | **Not built** |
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
alembic upgrade head               # Phase 4 adds columns: this step is REQUIRED when upgrading
uvicorn app.main:app --reload --port 8000

# 3. Frontend (second PowerShell window)
cd frontend
npm install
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
`QUERY_TIMEOUT_SECONDS=15`, `QUERY_MAX_ROWS=500`, `QUERY_MEMORY_LIMIT=512MB`, `JOB_WORKERS=4`, `CHAT_MEMORY_EXCHANGES=5`,
`CHAT_LIST_LIMIT=20`, `HEALTH_TIMEOUT_SECONDS=30`, `STARTER_QUESTION_COUNT=6`.

### Run the tests

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m pytest
```

The tests never call a real AI service, so they are free and need no key.

## How the pieces work

### Data health check (`services/health.py`)
Runs at upload on the same DuckDB table the AI queries. It looks for: exact duplicate rows, blank values, placeholder text
(`N/A`, `-`, `unknown`), columns that mix numbers or dates with text, unusual numeric values, the same category written several
ways (`North` / `north `), and columns with a single value. Each finding has a severity and a plain-English suggested fix.
The report also lists what was checked and its limits. The duplicate, placeholder, mixed-type and spelling findings are passed to the AI as
"known data issues", so its SQL can cope (for example `TRY_CAST`, `lower(trim(...))`). A failing health check never blocks an upload.

### Asking questions
```
POST /ask -> 202 at once -> background job: describe data -> AI writes SQL -> validator -> locked-down DuckDB -> answer (+ chart)
                                  ^---- error / rejected / suspicious: tell the AI, retry ----|
browser <-- live progress (Server-Sent Events)
```
1. The AI sees a description of your table (names, types, summaries, first 5 rows), known data issues, and the text of your last few
   questions. It never receives the whole dataset.
2. Layer 1, the validator: only one read-only `SELECT` over the table `data`. Layer 2, the engine: a fresh in-memory DuckDB per question
   with file/network access off, settings locked, a time limit and a row limit.
3. Charts: the AI only says what to draw; `services/charts.py` builds the Vega-Lite spec from the real result rows (no invented data, no URLs).
4. Everything is saved in `chat_exchanges`, which is both the chat history and the job record.

### Verify mode (`services/verify.py`)
"Verify this answer" asks the AI to work the answer out again **without showing it the first query or its result**, using a different
prompt. The second SQL passes the same safety checks. Then **code, not the AI**, compares the two results: row order, column order and
column names are ignored, extra columns are allowed, and rounding is tolerated (64.17 vs 64.1688). The outcome is `match`, `differs`,
`inconclusive` (for example the result was cut off at 500 rows) or `failed`. You see both queries and results side by side.

### Starter questions (`services/starters.py`)
Generated by the AI the first time you open a dataset, then stored. If the AI isn't set up or fails, plain templates built from your column
types are shown instead, and the page says which kind you are looking at. "New ideas" asks again.

## Known limitations

- **Verify mode is a consistency check, not proof.** Both queries come from the same AI model. If it misunderstands your question the same
  way twice, they will agree and both be wrong. Disagreement is a strong warning; agreement only makes an error less likely.
  The second query is asked to be structured differently, but there is no guarantee it will be.
- **Verify can't compare results cut off at 500 rows** (it says "inconclusive").
- **The health check suggests fixes but never applies them.** Unusual-value detection uses a wide rule (3x the interquartile range) and is always low
  priority, because skewed data has legitimate big values. Only the first 60 columns are checked. Duplicates are rows identical in every column.
  Placeholder detection also flags real categories such as "Unknown" (as low priority).
- **Starter questions from the AI are suggestions:** a few may not work perfectly. Basic ones are only templates.
- **Charts and the new screens were checked in headless tests, not in a browser** by the developer. Spacing and colours are untested.
- **Only bar, line, scatter and pie charts**, always from the last query's result. No histograms.
- **Jobs live in the server process.** A restart marks in-flight questions and checks as failed. One question at a time per dataset; 4 at once server-wide.
- **Saved chats contain query results** (up to 500 rows each, stored as JSON in PostgreSQL). "Clear chat" or deleting the dataset removes them.
- **The AI remembers its own earlier answers**, so a wrong answer can mislead a follow-up. Use "Clear chat" to start fresh.
- **Data leaves your machine:** the description (5 sample rows), up to 20 rows of each query result, and recent questions and answers go to the AI provider.
- **Provider testing status:** Gemini has been used with a real key. The Anthropic client has only been tested against a fake server.
- **The profile page and the AI use different tools** (pandas vs DuckDB) and can disagree on types, e.g. an ID like `001`.
- No per-user usage caps or rate limiting; the locked-down engine is not a container; Excel: first sheet only; login token in `localStorage`.
  Tests use SQLite (the main flows were also run on real PostgreSQL).
