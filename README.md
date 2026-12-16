# InsightFlow

An AI data analyst you will be able to ask questions in plain language about your own spreadsheets.

**Current status: Phase 1 of 5.** You can create an account, upload a CSV or Excel file, and see a profile of it
(column types, blank cells, basic stats, first rows). Asking questions, charts and insights are **not built yet**.

## What works in Phase 1

| Feature | Status |
|---|---|
| Register / log in (argon2 password hashing, JWT) | Working |
| Upload `.csv` / `.xlsx` with size and type checks | Working |
| Data profile: types, nulls, distinct counts, stats, 5 sample rows | Working |
| Preview first 50 rows, list and delete your files | Working |
| Ask questions, SQL generation, charts, AI of any kind | **Not built (Phase 2+)** |
| Email verification, password reset | **Not built** |

## Folder layout

```
backend/    FastAPI app, database models, migrations, tests
frontend/   React (Vite) + Tailwind app
```

## Setup on Windows (PowerShell)

You need: Python 3.11+, Node.js 18+, and PostgreSQL running on port 5432.

### 1. Create the database

```powershell
psql -U postgres -h localhost -p 5432 -c "CREATE DATABASE insightflow;"
```

If `psql` is not recognised, either use pgAdmin to create a database named `insightflow`, or call psql by its
full path, e.g. `& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -h localhost -p 5432 -c "CREATE DATABASE insightflow;"`
(change `16` to your version).

### 2. Backend

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

If activation is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and try again.

Open `backend\.env` and set:
- `DATABASE_URL`: put your own PostgreSQL password in place of `YOUR_PASSWORD`
- `SECRET_KEY`: generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`

Then create the tables and start the server:

```powershell
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

### 3. Frontend (a second PowerShell window)

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

### 4. Run the tests

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m pytest
```

## How uploads are handled

Every upload is converted into one canonical file: a UTF-8, comma-separated CSV stored under a random generated
name (your original filename is only kept for display). This means later phases only have to read one format.
CSVs saved by Excel in Windows-1252 encoding and CSVs using `;`, tab or `|` as separator are converted
automatically. Text is copied as typed, so an ID like `007` stays `007`.

## Known limitations

- **No AI yet.** The question-answering agent starts in Phase 2.
- **Excel: first sheet only.** Other sheets in a workbook are ignored.
- **Dates:** only ISO-style dates (`2024-03-15`) are detected as dates. Formats like `03/04/2024` stay "text" because
  they can't be told apart from day-first vs month-first.
- **Whole file is read into memory** while profiling. Fine for the 25 MB default limit, not for huge files.
- **Excel uploads** are loaded fully by `openpyxl`; a maliciously crafted .xlsx (zip bomb) could use a lot of memory.
- **Login token is kept in browser localStorage.** This survives a refresh, but any script running on the page could
  read it. Moving to an httpOnly cookie is a possible later upgrade.
- **No rate limiting** on login or upload.
- **Tests use SQLite**, not PostgreSQL. The migration and a full register, upload, list, preview flow were also run
  once against a real PostgreSQL server during development, but that check isn't part of the automated tests.
- **Uploaded files live on the local disk** of the machine running the backend.
