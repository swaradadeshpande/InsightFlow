"""The background job that answers one question.

It runs outside the web request (see jobs.py). It reports progress to the progress broker,
and saves the final result into the chat_exchanges row, which is both the job record and
the chat history.
"""
import logging
from dataclasses import asdict
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import database
from app.core.config import settings
from app.models.chat import ChatExchange
from app.models.dataset import Dataset
from app.services.agent import HistoryItem, Step, run_agent
from app.services.charts import build_chart
from app.services.health import notes_for_ai
from app.services.llm_client import LLMClient, LLMError
from app.services.progress import progress_broker
from app.services.query_engine import QueryEngine, QueryError
from app.services.schema_context import build_schema_context

logger = logging.getLogger(__name__)


def load_history(db: Session, exchange: ChatExchange, limit: int) -> list[HistoryItem]:
    """The last few answered questions in this dataset's chat, oldest first."""
    if limit <= 0:
        return []
    rows = db.scalars(
        select(ChatExchange)
        .where(
            ChatExchange.dataset_id == exchange.dataset_id,
            ChatExchange.id < exchange.id,
            ChatExchange.status == "answered",
        )
        .order_by(ChatExchange.id.desc())
        .limit(limit)
    ).all()
    return [HistoryItem(question=r.question, sql=r.sql, answer=r.answer or "") for r in reversed(rows)]


def run_question_job(exchange_id: int, llm: LLMClient) -> None:
    db = database.SessionLocal()

    def publish(stage: str, message: str) -> None:
        progress_broker.publish(exchange_id, stage, message)

    try:
        exchange = db.get(ChatExchange, exchange_id)
        if exchange is None:  # the chat was cleared while the job was waiting to start
            return
        dataset = db.get(Dataset, exchange.dataset_id)
        if dataset is None:
            return

        try:
            publish("profiling", "Looking at the structure of your data…")
            with QueryEngine(
                settings.upload_path / dataset.stored_filename,
                max_rows=settings.query_max_rows,
                timeout_seconds=settings.query_timeout_seconds,
                memory_limit=settings.query_memory_limit,
            ) as engine:
                context = build_schema_context(engine, notes_for_ai(dataset.health))
                history = load_history(db, exchange, settings.chat_memory_exchanges)
                result = run_agent(
                    exchange.question,
                    engine,
                    context,
                    llm,
                    max_retries=settings.agent_max_retries,
                    max_steps=settings.agent_max_steps,
                    llm_result_rows=settings.llm_result_rows,
                    history=history,
                    progress=publish,
                )

            chart = None
            steps = list(result.steps)
            if result.chart_request is not None and result.rows:
                publish("drawing_chart", "Drawing a chart…")
                outcome = build_chart(result.chart_request, result.columns, result.rows, result.truncated)
                chart = outcome.chart
                if outcome.chart is None and outcome.note:
                    steps.append(Step("chart", outcome.note))

            exchange.status = result.status
            exchange.answer = result.answer
            exchange.grounded = result.grounded
            exchange.sql = result.sql
            exchange.columns = result.columns
            exchange.rows = result.rows
            exchange.truncated = result.truncated
            exchange.chart = chart
            exchange.steps = [asdict(s) for s in steps]
            exchange.failures = result.failures
        except (LLMError, QueryError) as exc:
            exchange.status, exchange.error = "failed", str(exc)
        except Exception:
            # Details go to the server log, not to the user's screen
            logger.exception("Question job %s crashed", exchange_id)
            exchange.status = "failed"
            exchange.error = "Something went wrong while answering. Please try again."

        exchange.finished_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        logger.exception("Could not save the result of question job %s", exchange_id)
        db.rollback()
    finally:
        db.close()
        # Only after the result is saved: the event stream reads the final state from the database
        progress_broker.finish(exchange_id)


def mark_orphaned_jobs_failed() -> int:
    """After a restart, any question still marked "running" can never finish: mark it failed."""
    db = database.SessionLocal()
    try:
        stuck = db.scalars(select(ChatExchange).where(ChatExchange.status == "running")).all()
        for exchange in stuck:
            exchange.status = "failed"
            exchange.error = "The server restarted while this question was being answered. Please ask again."
            exchange.finished_at = datetime.now(timezone.utc)
        verifying = db.scalars(select(ChatExchange).where(ChatExchange.verification_status == "running")).all()
        for exchange in verifying:
            exchange.verification = {
                "status": "failed", "sql": None, "columns": [], "rows": [], "truncated": False, "details": [], "attempts": 0,
                "summary": "The server restarted while this answer was being checked. Please try again.",
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }
            exchange.verification_status = "failed"
        db.commit()
        return len(stuck) + len(verifying)
    finally:
        db.close()
