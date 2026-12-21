"""Running the benchmark through the REAL pipeline (the same code the web app uses, minus HTTP and the database).

    python -m benchmark.run --check-only      # no AI: checks the answer key itself
    python -m benchmark.run --limit 5         # a cheap first try
    python -m benchmark.run                   # everything
    python -m benchmark.run --verify          # also try "Verify this answer" on every answer
    python -m benchmark.run --max-retries 0,3 # with and without the retry loop
"""
import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from collections.abc import Callable

from app.core.config import settings
from app.services.agent import run_agent
from app.services.health import compute_health_safely, notes_for_ai
from app.services.llm_client import LLMClient, LLMError, LLMNotConfigured, build_llm_client
from app.services.query_engine import QueryEngine, QueryError
from app.services.schema_context import build_schema_context
from app.services.verify import run_verification
from benchmark.cases import Case, select_cases
from benchmark.datasets import BENCH_DIR, dataset_path, is_available, load_frame
from benchmark.report import console_summary, render_markdown, summarize
from benchmark.scoring import (
    Verdict, answer_mentions, check_table, check_unanswerable, check_value,
)

RESULTS_DIR = BENCH_DIR / "results"
MAX_CONSECUTIVE_PROVIDER_ERRORS = 3


@dataclass
class RunConfig:
    max_retries: int = 3
    max_steps: int = 8
    verify: bool = False
    delay: float = 3.0


class CountingLLM(LLMClient):
    """Wraps a client to count how many AI calls a question used."""

    def __init__(self, inner: LLMClient):
        self.inner, self.calls = inner, 0

    def complete(self, system, messages):
        self.calls += 1
        return self.inner.complete(system, messages)


# ---------------------------------------------------------------------------------------
# Scoring one pipeline result
# ---------------------------------------------------------------------------------------
def score(case: Case, options: list, result) -> Verdict:
    if case.kind == "unanswerable":
        return check_unanswerable(result.status, result.grounded, result.answer)
    if result.status != "answered":
        return Verdict(False, "the pipeline did not produce a final answer: " + (result.answer or "")[:120])
    if case.kind == "value":
        return check_value(options, result.columns, result.rows)
    return check_table(options, result.columns, result.rows)


# ---------------------------------------------------------------------------------------
# Running one question
# ---------------------------------------------------------------------------------------
def run_case(case: Case, llm: LLMClient, config: RunConfig, health_cache: dict) -> dict:
    options = case.expected_options(load_frame(case.dataset))
    counter = CountingLLM(llm)
    record = {"id": case.id, "dataset": case.dataset, "category": case.category, "question": case.question, "kind": case.kind}
    started = time.monotonic()
    try:
        path = dataset_path(case.dataset)
        if case.dataset not in health_cache:  # same as production: the health report is computed once, at upload
            health_cache[case.dataset] = compute_health_safely(path)
        with QueryEngine(
            path, max_rows=settings.query_max_rows, timeout_seconds=settings.query_timeout_seconds,
            memory_limit=settings.query_memory_limit,
        ) as engine:
            context = build_schema_context(engine, notes_for_ai(health_cache[case.dataset]))
            result = run_agent(
                case.question, engine, context, counter, max_retries=config.max_retries,
                max_steps=config.max_steps, llm_result_rows=settings.llm_result_rows,
            )
            verification = None
            if config.verify and result.grounded and result.sql and result.rows:
                try:
                    outcome = run_verification(case.question, result.columns, result.rows, result.truncated, engine, context, counter)
                    verification = {"status": outcome.status, "summary": outcome.summary, "sql": outcome.sql}
                except LLMError as exc:
                    verification = {"status": "failed", "summary": str(exc), "sql": None}
    except (LLMError, QueryError) as exc:
        return {**record, "verdict": "error", "reason": str(exc), "llm_calls": counter.calls, "seconds": round(time.monotonic() - started, 2)}

    verdict = score(case, options, result)
    return {
        **record,
        "verdict": "correct" if verdict.correct else "incorrect",
        "reason": verdict.reason,
        "status": result.status, "grounded": result.grounded, "failures": result.failures,
        "answer": result.answer, "sql": result.sql, "columns": result.columns, "rows": result.rows[:5],
        "answer_states_value": answer_mentions(options, result.answer) if case.kind == "value" else None,
        "verify": verification,
        "llm_calls": counter.calls, "seconds": round(time.monotonic() - started, 2),
    }


def evaluate(cases: list[Case], llm: LLMClient, config: RunConfig, on_record: Callable[[dict], None],
             sleep: Callable[[float], None] = time.sleep) -> list[dict]:
    records, health_cache, streak = [], {}, 0
    for index, case in enumerate(cases):
        record = run_case(case, llm, config, health_cache)
        records.append(record)
        on_record(record)
        streak = streak + 1 if record["verdict"] == "error" else 0
        if streak >= MAX_CONSECUTIVE_PROVIDER_ERRORS:
            print(f"\nStopping early: {streak} provider errors in a row ({record['reason']}).\n"
                  "Fix the problem (key, quota, outage) and continue later with --resume.")
            break
        if index < len(cases) - 1 and config.delay:
            sleep(config.delay)
    return records


# ---------------------------------------------------------------------------------------
# Checking the answer key itself (no AI)
# ---------------------------------------------------------------------------------------
def check_reference_answers(cases: list[Case]) -> list[tuple[Case, Verdict]]:
    """Run each case's reference SQL and confirm it agrees with the pandas answer."""
    outcomes = []
    for case in cases:
        if case.kind == "unanswerable":
            continue
        options = case.expected_options(load_frame(case.dataset))
        with QueryEngine(dataset_path(case.dataset), max_rows=settings.query_max_rows) as engine:
            result = engine.run(case.sql)
        verdict = (check_value if case.kind == "value" else check_table)(options, result.columns, result.rows)
        outcomes.append((case, verdict))
    return outcomes


# ---------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------
def _csv(value: str | None) -> list[str] | None:
    return [part.strip() for part in value.split(",") if part.strip()] if value else None


def _load_done(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m benchmark.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check-only", action="store_true", help="verify the answer key with the reference SQL; no AI is used")
    parser.add_argument("--datasets", help="comma-separated: sales,titanic,tips,penguins")
    parser.add_argument("--ids", help="comma-separated question ids, e.g. sales-01,tips-03")
    parser.add_argument("--categories", help="comma-separated: aggregate,filter,group_by,top_n,ratio,date,unanswerable")
    parser.add_argument("--limit", type=int, help="run only the first N questions")
    parser.add_argument("--max-retries", default="3", help="retries per question; give two values (0,3) to compare")
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--verify", action="store_true", help="also run Verify mode on every answer (more AI calls)")
    parser.add_argument("--delay", type=float, default=3.0, help="seconds to wait between questions (rate limits)")
    parser.add_argument("--resume", help="continue a previous .jsonl results file")
    parser.add_argument("--yes", action="store_true", help="don't ask for confirmation before using the AI")
    args = parser.parse_args(argv)

    cases = select_cases(_csv(args.datasets), _csv(args.ids), _csv(args.categories))
    missing = sorted({c.dataset for c in cases if not is_available(c.dataset)})
    if missing:
        print(f"Skipping datasets that are not downloaded: {', '.join(missing)}. Run: python -m benchmark.fetch_datasets")
        cases = [c for c in cases if c.dataset not in missing]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        print("No questions to run.")
        return 1

    if args.check_only:
        outcomes = check_reference_answers(cases)
        bad = [(c, v) for c, v in outcomes if not v.correct]
        for case, verdict in outcomes:
            print(f"{'PASS' if verdict.correct else 'FAIL'}  {case.id:<12} {verdict.reason}")
        print(f"\nAnswer key: {len(outcomes) - len(bad)}/{len(outcomes)} reference queries agree with the pandas answers "
              f"({sum(1 for c in cases if c.kind == 'unanswerable')} unanswerable questions are not checkable this way).")
        return 1 if bad else 0

    try:
        llm = build_llm_client(settings)
    except LLMNotConfigured as exc:
        print(exc)
        return 1

    retry_values = [int(v) for v in args.max_retries.split(",")]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    estimate = len(cases) * (3 + (2 if args.verify else 0)) * len(retry_values)
    print(f"{len(cases)} question(s) x {len(retry_values)} setting(s) on {settings.llm_provider}/{settings.llm_model}: roughly {estimate} AI calls "
          f"(about {estimate * args.delay / max(len(retry_values), 1) / 60 + estimate * 4 / 60:.0f}+ minutes). This uses your API quota.")
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        return 1

    for retries in retry_values:
        config = RunConfig(max_retries=retries, max_steps=args.max_steps, verify=args.verify, delay=args.delay)
        out_path = Path(args.resume) if args.resume and len(retry_values) == 1 else RESULTS_DIR / f"{stamp}_{settings.llm_model}_r{retries}.jsonl".replace(":", "-").replace("/", "-")
        done = [r for r in _load_done(out_path) if r["verdict"] in ("correct", "incorrect")]
        finished = {r["id"] for r in done}
        todo = [c for c in cases if c.id not in finished]
        print(f"\n--- max_retries={retries}: {len(todo)} to run" + (f", {len(finished)} already done" if finished else ""))

        def save(record: dict, path: Path = out_path) -> None:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            mark = {"correct": "ok  ", "incorrect": "WRONG", "error": "ERROR"}[record["verdict"]]
            print(f"  {mark} {record['id']:<12} {record['seconds']:>5.1f}s  {record['reason'][:70]}")

        evaluate(todo, llm, config, save)
        records = [r for r in _load_done(out_path)]
        # the report uses the latest record per question (a re-run replaces an earlier provider error)
        latest = {r["id"]: r for r in records}
        ordered = [latest[c.id] for c in cases if c.id in latest]
        summary = summarize(ordered)
        meta = {"provider": settings.llm_provider, "model": settings.llm_model, "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "max_retries": retries, "max_steps": args.max_steps, "verify": args.verify}
        print(console_summary(summary, meta))
        report_path = out_path.with_suffix(".md")
        report_path.write_text(render_markdown(summary, ordered, meta), encoding="utf-8")
        print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
