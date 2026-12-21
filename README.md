# InsightFlow

**An AI data analyst you can check.** Upload a spreadsheet, see how healthy the data is, ask questions in plain English, and get the
answer together with the SQL that produced it, the result table, and a chart when it helps. Every answer can be double-checked by
working it out a second way. A built-in benchmark measures how often it is right.

> Status: **all five planned phases are built.** What is *not* built is listed honestly under
> [What is not built](#what-is-not-built) and [Known limitations](#known-limitations). See also [DECISIONS.md](DECISIONS.md) for why it is built this way.

## What it does

| Feature | Notes |
|---|---|
| Accounts | Register / log in, passwords hashed with argon2, JWT sessions |
| Upload `.csv` / `.xlsx` | Type and size checks, converted to one clean UTF-8 CSV under a random name |
| **Data health check** | Duplicates, blanks, placeholder text (`N/A`), mixed numbers and text, unusual values, inconsistent spelling. Suggested fixes only; nothing is changed |
| **Ask in plain English** | The AI writes SQL, it is validated and run in a locked-down database; you see answer + SQL + table |
| Self-correction | If the SQL fails or looks wrong, the AI is told why and retries (up to 3 times) |
| **Charts** | Bar, line, scatter, pie, built from the real result rows |
| Live progress | Questions run as background jobs; steps stream to the page (Server-Sent Events) |
| Chat history and follow-ups | Saved per dataset; "and for the South?" works |
| **Verify this answer** | Answer worked out a second way, blind to the first; results compared by code |
| Starter questions | AI suggestions, with a no-AI fallback that says it is basic |
| **Benchmark** | 54 questions with a cross-checked answer key; measures accuracy, retry value, verify precision |

## Architecture

![Architecture diagram: browser, FastAPI backend with agent loop and two safety layers, PostgreSQL, DuckDB and the AI provider](docs/architecture.svg)

**A question's journey**

1. The browser sends `POST /api/datasets/{id}/ask`. The server saves the question and **returns immediately**; the work happens in a background job.
2. The job opens a fresh in-memory **DuckDB** copy of your data and builds a short description of it: column names and types, a summary per column,
   the first 5 rows, and the health check's "known issues".
3. The **agent loop** asks the AI for one JSON action: `run_sql` or `answer`. The AI never touches the database.
4. **Safety layer 1:** a parser-based validator allows only one read-only `SELECT` over the table `data`.
   **Safety layer 2:** DuckDB has file and network access switched off, its settings locked, and a time and row limit.
5. Errors, rejected SQL and suspicious results (no rows, all NULL) are fed back to the AI to retry. Everything is capped (3 retries, 8 AI calls).
6. The AI writes a short answer and may request a chart. The backend builds the chart from the real rows.
7. The finished question is saved; progress events reach the browser as they happen.

**What the AI provider sees:** column names, types, summaries, 5 sample rows, up to 20 rows of each query result, and your last few questions
and answers. Never the whole dataset.

## Quick start (Windows PowerShell)

You need Python 3.11+, Node.js 18+ and PostgreSQL on port 5432.

```powershell
# 1. Database (once)
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE insightflow;"

# 2. Backend
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env        # then edit .env (see below)
alembic upgrade head               # creates / updates the tables (required after every upgrade)
uvicorn app.main:app --reload --port 8000

# 3. Frontend (second PowerShell window)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 (API docs: http://localhost:8000/docs). **Run one backend process only** (no `--workers 2`): live progress lives in that process's memory.

### Configuration (`backend\.env`)

| Variable | Needed? | Meaning |
|---|---|---|
| `DATABASE_URL` | yes | e.g. `postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/insightflow` (URL-encode special characters) |
| `SECRET_KEY` | yes | 32+ characters: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` | for AI features | `gemini` or `anthropic`, your key, and a model name from the provider's docs (names change often, so there is no default) |
| `MAX_UPLOAD_MB` | no | default 25 |
| `AGENT_MAX_RETRIES`, `AGENT_MAX_STEPS`, `LLM_RESULT_ROWS` | no | defaults 3, 8, 20 |
| `QUERY_TIMEOUT_SECONDS`, `QUERY_MAX_ROWS`, `QUERY_MEMORY_LIMIT` | no | defaults 15, 500, 512MB |
| `JOB_WORKERS`, `CHAT_MEMORY_EXCHANGES`, `CHAT_LIST_LIMIT`, `HEALTH_TIMEOUT_SECONDS`, `STARTER_QUESTION_COUNT` | no | defaults 4, 5, 20, 30, 6 |

Without the `LLM_` settings everything except asking, verifying and AI starter questions works. Never commit `.env`.

## Measuring accuracy: the benchmark

54 questions over 4 datasets: the bundled sales sample (23) and three public datasets (Titanic 13, tips 9, penguins 9).
Question types: aggregates, filters, group-bys, top-N, ratios, dates, and 4 questions the data **cannot** answer
(the right behaviour is to say so, not to invent a number).

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m benchmark.fetch_datasets           # once: downloads the 3 public datasets (checksum-verified)
python -m benchmark.run --check-only         # no AI, no cost: verifies the answer key itself
python -m benchmark.run --limit 5            # a cheap first try with your model
python -m benchmark.run                      # all 54 questions
python -m benchmark.run --verify             # also test Verify mode on every answer
python -m benchmark.run --max-retries 0,3    # with and without the retry loop
```

It runs the **real pipeline** (same code as the app, without HTTP or the database), shows an estimate of the AI calls and asks before spending
your quota (`--yes` skips the question), and writes `benchmark/results/<time>_<model>_r<N>.jsonl` plus a Markdown report with accuracy by dataset and
question type, the wrong answers with their SQL, the retry loop's value, and (with `--verify`) how well Verify mode separated right from wrong.
Interrupted or rate-limited runs continue with `--resume <file.jsonl>`; provider errors are excluded from accuracy and listed.

**How answers are scored:** by the *result table* the pipeline produced, not the wording. Counts must match exactly; other numbers within 0.1% or as a correct rounding
to 2+ decimals (so 29.7 is accepted for 29.699 but 30 is not). Table questions ignore row order and column names but a column may not be missing.
**How the answer key is trusted:** each expected answer is computed twice, with pandas and with hand-written SQL, and a test fails if they disagree.

**Results:** no accuracy figure is published here, because it can only be measured with *your* model and key. After your first full run, record it here:

| Date | Model | Settings | Accuracy | Notes |
|---|---|---|---|---|
| _(run `python -m benchmark.run` and fill this in)_ | | | | |

What the benchmark has already found: DuckDB's CSV loader silently turned `Yes`/`No` columns into `True`/`False`, changing the user's labels. Fixed in the query engine, with tests.

## Quality

- **371 automated tests, 94% line coverage** of `app/` and `benchmark/`. They never call a real AI service: a scripted fake AI drives the agent, verify and benchmark tests.
  A perfect "oracle" assistant must score 100% on the benchmark and a saboteur 0%, which proves the harness can tell good from bad.
- `ruff` lint is clean (`pip install -r requirements-dev.txt`, then `ruff check app tests benchmark alembic`).
- Tests run on SQLite for speed. The migrations and the main flows (upload, health, ask with live progress, verify, starters) were also run
  against a real PostgreSQL server during development, but that is not part of the automated suite.
- Run: `cd backend; python -m pytest` (add `--cov=app --cov=benchmark` for coverage). 3 tests need the public datasets and skip themselves until you run `fetch_datasets` (368 pass and 3 skip before, 371 pass after).

## Project layout

```
backend/
  app/            FastAPI app: api/routes (auth, datasets, chat, insights, assistant), services, models, schemas, core
    services/     agent.py, sql_validator.py, query_engine.py, health.py, verify.py, charts.py, starters.py,
                  llm_client.py, jobs.py, progress.py, question_job.py, verify_job.py, file_storage.py, profiling.py, schema_context.py
  alembic/        database migrations (0001 users+datasets, 0002 chat, 0003 health/verify/starters)
  benchmark/      cases.py (54 questions), scoring.py, runner.py, report.py, datasets.py, data/sales.csv
  tests/          20 test modules
frontend/         React + Vite + Tailwind (src/pages, src/components, src/api)
docs/             architecture.svg
DECISIONS.md      why it is built this way
```

## What is not built

- Cleaning the data for you (the health check only suggests fixes) and saving a chat as a re-runnable report.
- Email verification, password reset, per-user usage limits, rate limiting.
- Histograms and other chart types; Excel sheets beyond the first.
- Deployment tooling (Docker, HTTPS, hosting): this is a local development project.

## Known limitations

**Accuracy**
- **The AI can be wrong.** It can write a query that runs perfectly but answers a different question. Check the SQL; use the benchmark to know how often on your model.
- **Verify mode is a consistency check, not proof.** Both queries come from the same model, so a shared misunderstanding passes. Disagreement is a strong warning; agreement only makes an error less likely.
  Verify cannot fully compare results cut off at 500 rows.
- **The benchmark is small and author-written** (54 questions, 4 datasets, one clear answer each). It is good for spotting regressions and comparing settings,
  not a claim about real-world accuracy, which would be lower on vaguer questions. Results vary between runs.
- Gemini has been used with a real key; the **Anthropic client has only been tested against a fake server**.

**Data and privacy**
- Sample rows, up to 20 rows of each query result, and recent questions/answers go to the AI provider. Don't upload data you aren't allowed to share with them.
- Saved chats store up to 500 result rows per question as JSON in PostgreSQL. "Clear chat" or deleting the dataset removes them.
- The AI sees its own earlier answers, so a wrong answer can mislead a follow-up. "Clear chat" starts fresh.
- The health check suggests but never fixes; its unusual-value rule is deliberately wide and low priority; only the first 60 columns are checked;
  real categories such as "Unknown" can be flagged as placeholders.
- The profile table and the AI use different tools (pandas vs DuckDB) and can disagree on types (an ID like `001` is a number in one, text in the other).
  Only ISO dates (`2024-03-15`) are detected in the profile. Excel: first sheet only. The whole file is read into memory (fine at the 25 MB limit).

**Engineering**
- **Jobs live in one server process.** A restart marks in-flight questions as failed; several server processes would need a shared progress broker
  (or Celery/Redis behind the `JobRunner` interface). One question at a time per dataset; 4 at once server-wide.
- The locked-down query engine is strong for this purpose but **is not a container**; there is no per-user rate limiting.
- Chart rendering and the React screens were checked by compiling and by rendering chart specs headlessly through the real Vega engine,
  **not by a person in a browser**. Expect to tweak spacing and colours.
- The login token is kept in `localStorage` (readable by any script on the page; an httpOnly cookie would be safer).
- Developed and tested on Linux; the Windows commands above are written for PowerShell but were not run on Windows.
