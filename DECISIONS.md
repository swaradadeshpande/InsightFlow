# Design decisions

Why InsightFlow is built the way it is. Each entry: what was chosen, what was rejected, and the trade-off.

## 1. SQL, not "let the AI see the data"
**Chosen:** the AI is given a description of the table (names, types, summaries, 5 sample rows) and writes a SQL query; the
database does the maths. **Rejected:** sending the rows to the model and asking it to calculate.
**Why:** models are unreliable at arithmetic over many rows, it's expensive, and it sends your whole file to a third party.
With SQL the numbers come from a database, the query is visible and checkable, and only a small slice of the data leaves the machine.
**Trade-off:** the AI must understand the table from a summary, so odd data (placeholders, mixed types) can trip it. The health
check feeds those findings to the AI to compensate.

## 2. DuckDB for running queries
**Chosen:** DuckDB, in memory, on a copy of the uploaded CSV. **Rejected:** loading every upload into PostgreSQL tables; pandas `eval`.
**Why:** no schema management per upload, fast analytical queries, and (decisive) it can switch off file and network access and lock its
settings, which makes a strong second safety layer. **Trade-off:** its CSV type detection has opinions. The benchmark found that
it turned `Yes`/`No` columns into True/False, which is now overridden (see the query engine).

## 3. Two safety layers for AI-written SQL
**Chosen:** (1) a parser-based validator that only allows one read-only `SELECT` over the table `data`, rejecting file functions, other
tables and anything that changes data; (2) a locked-down engine: external access off, config locked, time and row limits.
**Why two:** the validator can have gaps (a parser can disagree with the database); the locked engine means a gap isn't fatal.
**Trade-off:** it's not a container. For hostile multi-tenant hosting you would add real isolation.

## 4. A hand-written agent loop, no LangChain
**Chosen:** a ~150-line loop: the AI replies with one JSON action (`run_sql` or `answer`), errors are fed back, retries are capped.
**Why:** every step is visible and testable (a scripted fake AI drives all agent tests), and there's nothing hidden to debug.
**Trade-off:** I maintain the JSON protocol myself instead of using provider-specific tool calling.

## 5. Charts: the AI chooses, the backend builds
**Chosen:** the AI says `{"type": "bar", "x": "...", "y": "..."}`; `charts.py` validates the columns and builds the Vega-Lite spec from the
real result rows. **Rejected:** letting the AI write the whole spec.
**Why:** the AI can't invent or misquote data points, can't smuggle in URLs or expressions, and column names are mapped to safe field keys.
**Trade-off:** only bar, line, scatter and pie.

## 6. Background jobs on a thread pool behind an interface
**Chosen:** `JobRunner` with a thread-pool implementation; progress events in an in-memory broker streamed over Server-Sent Events.
**Rejected:** doing the work inside the request; Celery + Redis (heavy on Windows for a student project).
**Why:** a question takes 5 to 30 seconds. The row in `chat_exchanges` is both the job record and the chat history.
**Trade-off:** jobs live in one process. A restart loses in-flight work (it is marked failed on next start), and several server processes
would need a shared broker. The interface is where Celery would plug in.

## 7. Verify mode compares with code, not with the AI
**Chosen:** the AI is asked to answer again blind to the first attempt; code decides match / differs / inconclusive.
**Why:** an AI judging its own work tends to agree with itself. **Trade-off:** both queries come from the same model, so a shared
misunderstanding passes. The benchmark reports this limit with numbers (verify precision and recall).

## 8. The benchmark has two independent answer keys
**Chosen:** every question's expected answer is computed with pandas AND with hand-written SQL, and a test fails if they disagree.
Questions are worded to have one clear answer, and "which is highest" questions are rejected if the winner leads by under 2%.
**Why:** a benchmark whose answer key is wrong is worse than none. It already caught a real product bug (the Yes/No conversion).
**Trade-off:** 54 questions on 4 datasets written by the author: good for catching regressions and comparing settings, not a claim
about general accuracy.

## 9. Honest labelling everywhere
Every answer says whether it is backed by a query that ran; failures say they failed; AI-suggested things say they are AI-suggested;
the README lists what is not built. This follows from the project's rule: never call something complete if it is mocked, hardcoded or unconfigured.
