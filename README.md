# InsightFlow

**An AI data analyst you can check.** Upload a spreadsheet, ask questions in plain English, and get the answer *together with the SQL that produced it*, the result table, and a chart when it helps. Any answer can be double-checked by working it out a second way, and a built-in benchmark measures how often the whole thing is right.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![DuckDB](https://img.shields.io/badge/DuckDB-FFF000?logo=duckdb&logoColor=black)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

<!--
SCREENSHOTS: take 3 screenshots, save them in docs/screenshots/, then remove this comment wrapper.

## Screenshots
| Data health check | Answer with SQL and chart | Verify this answer |
|---|---|---|
| ![Data health](docs/screenshots/health.png) | ![Answer and chart](docs/screenshots/answer.png) | ![Verify](docs/screenshots/verify.png) |
-->

## Why this exists

Most "chat with your CSV" demos hand a file to an AI model and trust whatever number comes back. That is fine until the number is wrong and nobody can tell. InsightFlow is built around the opposite idea: **never ask the user to take the AI's word for it.**

- The AI doesn't calculate. It writes a SQL query, a database runs it, and the query is always shown.
- AI-written SQL can only *read*: it passes a parser-based validator and then runs in a locked-down database.
- The data is checked for problems before you ask anything (duplicates, `N/A` pretending to be data, numbers mixed with text), and the AI is told about them.
- Any answer can be verified: the AI works it out again without seeing the first attempt, and **code, not the AI,** compares the two results.
- A benchmark with a cross-checked answer key measures accuracy, instead of guessing.

## Features

| | |
|---|---|
| **Upload** | `.csv` and `.xlsx`, with type and size checks; converted to one clean UTF-8 CSV under a random name |
| **Data health check** | Duplicate rows, blank values, placeholder text, mixed numbers and text, unusual values, inconsistent spelling. Plain-English suggested fixes (suggestions only; your data is never changed) |
| **Ask in plain English** | Answer + the SQL used + the result table. Follow-up questions work ("and for the South region?") |
| **Self-correcting** | If the SQL fails or looks wrong, the AI is told why and retries (up to 3 times, with hard caps on cost) |
| **Charts** | Bar, line, scatter and pie, drawn from the real result rows |
| **Live progress** | Questions run as background jobs; steps stream to the page over Server-Sent Events |
| **Verify this answer** | A second, independent query; results compared by code (ignores row order, column names, and rounding) |
| **Starter questions** | AI-suggested, with a clearly labelled no-AI fallback |
| **Saved chats** | Per dataset, with "Clear chat" |
| **Benchmark** | 54 questions, 4 datasets, with accuracy, retry-loop and verify-mode reports |

## How it works

![Architecture diagram: browser, FastAPI backend with agent loop and two safety layers, PostgreSQL, DuckDB and the AI provider](docs/architecture.svg)

1. The browser sends a question. The server saves it and **returns immediately**; a background job does the work.
2. The job opens a fresh in-memory **DuckDB** copy of your data and builds a short description of it: column names and types, a summary per column, the first 5 rows, and the health check's known issues.
3. The **agent loop** asks the AI for one JSON action, `run_sql` or `answer`. The AI never touches the database.
4. **Safety layer 1:** a validator allows only one read-only `SELECT` over the table `data` (no file functions, no other tables, no writes).
   **Safety layer 2:** DuckDB has file and network access switched off, its settings locked, and time and row limits.
5. Errors, rejected SQL, and suspicious results (no rows, all `NULL`) go back to the AI to retry.
6. The AI writes a short answer and may request a chart; the backend builds the chart itself from the real rows, so data points can't be invented.
7. The finished question is saved and progress events reach the browser as they happen.

**What the AI provider sees:** column names, types, summaries, 5 sample rows, up to 20 rows of each query result, and your last few questions and answers. Never the whole dataset.

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| API | FastAPI (Python 3.11+) | async-friendly, typed, automatic API docs |
| App data | PostgreSQL, SQLAlchemy 2, Alembic | users, datasets, chat history, versioned migrations |
| Analytics engine | DuckDB | runs SQL directly on a CSV, no per-upload schema, and can be locked down (no file or network access) |
| SQL safety | sqlglot | real parsing instead of string matching |
| AI | Gemini or Anthropic over plain HTTPS, behind a small `LLMClient` interface | swappable; no agent framework, so every step is visible and testable |
| Background work | thread pool behind a `JobRunner` interface + SSE | no Redis needed on Windows; Celery can replace it later |
| Charts | Vega-Lite (`vega-embed`), built by the backend | declarative, safe (inline data only), loaded on demand |
| Frontend | React 18, Vite, Tailwind CSS | |
| Auth | argon2 password hashing, JWT | |
| Quality | pytest, pytest-cov, ruff | |

More on the reasoning (and the trade-offs) in [DECISIONS.md](DECISIONS.md).

## Getting started

**You need:** Python 3.11+, Node.js 18+, and PostgreSQL running on port 5432. Commands below are for Windows PowerShell.

```powershell
# 1. Create the database (once)
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE insightflow;"

# 2. Backend
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env          # then edit .env (see below)
alembic upgrade head                 # creates / updates the tables
uvicorn app.main:app --reload --port 8000

# 3. Frontend (a second PowerShell window)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 (API docs at http://localhost:8000/docs).

> macOS / Linux: use `python3 -m venv venv`, `source venv/bin/activate` and `cp .env.example .env`; everything else is the same.

**Run exactly one backend process** (no `--workers 2`): live progress is kept in that process's memory.

### Configuration (`backend/.env`)

```ini
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/insightflow   # URL-encode special characters: @ becomes %40
SECRET_KEY=                  # 32+ characters: python -c "import secrets; print(secrets.token_urlsafe(48))"

# For the AI features (everything else works without these)
LLM_PROVIDER=gemini          # or: anthropic
LLM_API_KEY=your-key-here
LLM_MODEL=a-model-name       # see the provider's docs; model names change often, so there is no default
```

Tuning options (limits, timeouts, worker count) are listed in [`backend/.env.example`](backend/.env.example). **Never commit `.env`.**

### First run

1. Register an account and upload a CSV or Excel file (a sample is in `backend/benchmark/data/sales.csv`).
2. Read the **Data health** panel. It lists problems with suggested fixes.
3. Click one of the **starter questions**, or ask your own, e.g. *"Show revenue by category as a bar chart."*
4. Open **Show the SQL used** and **How it got there**. Click **Verify this answer** to have it checked a second way.

## Measuring accuracy: the benchmark

54 questions over four datasets: a bundled sales sample, plus Titanic, tips and penguins (downloaded on demand). It covers aggregates, filters, group-bys, top-N, ratios and dates, and **4 questions the data cannot answer**, where the correct behaviour is to say so.

```powershell
cd backend
python -m benchmark.fetch_datasets         # once: downloads the 3 public datasets (checksum-verified)
python -m benchmark.run --check-only       # free, no AI: verifies the answer key itself
python -m benchmark.run --limit 5          # a cheap first run with your model
python -m benchmark.run --verify           # all questions, also testing Verify mode
python -m benchmark.run --max-retries 0,3  # with and without the retry loop
```

- It runs the **real pipeline** (the same code as the app) and asks before spending your API quota.
- **The answer key is cross-checked:** every expected answer is computed twice, with pandas and with hand-written SQL, and a test fails if they disagree. Winners must lead by more than 2% so there are no coin-flip answers.
- **Scoring** looks at the result table, not the wording. Counts must be exact; other numbers within 0.1% or a correct rounding (29.7 is accepted for 29.699, 30 is not).
- It writes a report with accuracy by dataset and question type, every wrong answer with its SQL, the retry loop's value, and how well Verify mode separated right from wrong.
- A perfect scripted assistant must score 100% and a deliberately bad one 0%, which proves the harness can tell them apart.

The benchmark has already paid for itself: it caught DuckDB silently converting `Yes`/`No` columns into `True`/`False`, which changed users' labels. That is fixed in the query engine, with tests.

<!--
RESULTS: after your first full run, remove this comment wrapper and fill in your numbers.

| Date | Model | Settings | Accuracy | Notes |
|---|---|---|---|---|
| YYYY-MM-DD | model-name | max_retries=3, verify on | X/54 | e.g. verify flagged K of N wrong answers |
-->

## Quality

- **371 automated tests, 94% line coverage** (at the time of writing). They never call a real AI service: a scripted fake AI drives the agent, verify and benchmark tests.
- `ruff` is clean. Tests run on SQLite for speed; the migrations and main flows were also run against real PostgreSQL during development.
- Run them: `cd backend; pip install -r requirements-dev.txt; python -m pytest --cov=app --cov=benchmark`. Three tests skip themselves until you run `python -m benchmark.fetch_datasets`.

## Project layout

```
backend/
  app/            FastAPI app: api/routes, services, models, schemas, core
    services/     agent, sql_validator, query_engine, health, verify, charts, starters,
                  llm_client, jobs, progress, file_storage, profiling, ...
  alembic/        database migrations
  benchmark/      the 54 questions, scoring, runner, report, sample data
  tests/          test modules
frontend/         React + Vite + Tailwind
docs/             architecture diagram
DECISIONS.md      why it is built this way
```

## What is not built

Cleaning the data for you (the health check only suggests fixes); saving a chat as a re-runnable report; email verification and password reset; usage limits and rate limiting; more chart types; deployment tooling (Docker, HTTPS, hosting). This is a local development project, **not production-hardened.**

## Known limitations

- **The AI can be wrong.** It can write a query that runs perfectly but answers a different question. Check the SQL, and use the benchmark to learn how often this happens on your model.
- **Verify mode is a consistency check, not proof.** Both queries come from the same model, so a misunderstanding it repeats will pass. Disagreement is a strong warning; agreement only makes an error less likely.
- **The benchmark is small and author-written** (one clear answer per question). It is good for catching regressions and comparing settings, not a claim about real-world accuracy, which is lower on vaguer questions. Results vary between runs.
- **Privacy:** sample rows, up to 20 rows of each query result, and recent questions and answers are sent to the AI provider. Don't upload data you aren't allowed to share with them. Saved chats keep up to 500 result rows per question in your PostgreSQL database.
- **Jobs live in one server process:** a restart marks in-flight questions as failed, and several server processes would need a shared progress broker.
- The locked-down query engine is strong for this purpose but **is not a container**. The login token is kept in `localStorage`.
- Gemini has been used with a real key; the **Anthropic client has only been tested against a fake server**.
- Excel uploads read the first sheet only; the whole file is loaded into memory (25 MB default limit).

## Data sources

- `backend/benchmark/data/sales.csv` is a sample sales dataset used for testing the app and the benchmark.
- Titanic, tips and penguins are **not included** in this repository. `python -m benchmark.fetch_datasets` downloads them from the [seaborn-data](https://github.com/mwaskom/seaborn-data) repository. They belong to their original authors; check each source's terms before redistributing them.

## License

[MIT](LICENSE)

## Author

Built by **Swarada** · [GitHub](https://github.com/YOUR-USERNAME) · [LinkedIn](https://www.linkedin.com/in/YOUR-PROFILE)
