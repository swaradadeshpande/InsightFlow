"""Background job for "Verify this answer"."""
import logging
from datetime import datetime, timezone

from app.core import database
from app.core.config import settings
from app.models.chat import ChatExchange
from app.models.dataset import Dataset
from app.services.health import notes_for_ai
from app.services.llm_client import LLMClient, LLMError
from app.services.progress import progress_broker
from app.services.query_engine import QueryEngine, QueryError
from app.services.question_job import load_history
from app.services.schema_context import build_schema_context
from app.services.verify import TOLERANCE_NOTE, run_verification

logger = logging.getLogger(__name__)


def _failed(message: str) -> dict:
    return {"status": "failed", "summary": message, "sql": None, "columns": [], "rows": [], "truncated": False,
            "details": [], "attempts": 0, "note": TOLERANCE_NOTE, "finished_at": datetime.now(timezone.utc).isoformat()}


def run_verification_job(exchange_id: int, llm: LLMClient) -> None:
    db = database.SessionLocal()

    def publish(stage: str, message: str) -> None:
        progress_broker.publish(exchange_id, stage, message)

    try:
        exchange = db.get(ChatExchange, exchange_id)
        if exchange is None:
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
                outcome = run_verification(
                    exchange.question, exchange.columns, exchange.rows, exchange.truncated, engine, context, llm,
                    history=load_history(db, exchange, settings.chat_memory_exchanges), progress=publish,
                )
            verification = {
                "status": outcome.status, "summary": outcome.summary, "sql": outcome.sql, "columns": outcome.columns,
                "rows": outcome.rows, "truncated": outcome.truncated, "details": outcome.details,
                "attempts": outcome.attempts, "note": TOLERANCE_NOTE,
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }
        except (LLMError, QueryError) as exc:
            verification = _failed(f"The check could not be completed: {exc}")
        except Exception:
            logger.exception("Verification job %s crashed", exchange_id)
            verification = _failed("Something went wrong while checking this answer. Please try again.")

        exchange.verification = verification
        exchange.verification_status = verification["status"]
        db.commit()
    except Exception:
        logger.exception("Could not save the result of verification job %s", exchange_id)
        db.rollback()
    finally:
        db.close()
        progress_broker.finish(exchange_id)
