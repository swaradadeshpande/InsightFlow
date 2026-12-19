"""Data health report and starter questions for a dataset."""
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_llm_or_none, get_owned_dataset, stored_path
from app.core.config import settings
from app.core.database import get_db
from app.models.dataset import Dataset
from app.models.user import User
from app.schemas.chat import StarterQuestions
from app.services.health import compute_health_safely, notes_for_ai
from app.services.llm_client import LLMClient, LLMError
from app.services.query_engine import QueryEngine, QueryError
from app.services.starters import basic_questions, generate_ai_questions

router = APIRouter(prefix="/datasets", tags=["insights"])

# If the AI failed to suggest questions, don't hammer it on every page view
_AI_RETRY_AFTER = timedelta(minutes=10)
_MIN_AI_QUESTIONS = 3


@router.get("/{dataset_id}/health", response_model=dict[str, Any])
def get_health(dataset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The data health report. Computed at upload; for older datasets (or if it failed) computed now."""
    dataset = get_owned_dataset(db, user, dataset_id)
    report = dataset.health
    if report is None or report.get("status") == "unavailable":
        path = stored_path(dataset)
        if not path.exists():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored file is missing from disk.")
        report = compute_health_safely(path)
        dataset.health = report
        db.commit()
    return report


# ---- starter questions -----------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _usable(stored: dict | None, llm: LLMClient | None) -> bool:
    """Can we show what's already stored without generating again?"""
    if not stored:
        return False
    if stored.get("source") == "ai" or llm is None:
        return True
    attempted = stored.get("ai_attempted_at")
    if attempted is None:
        return False  # the stored ones were made without the AI, and now it is available: upgrade
    return _now() - datetime.fromisoformat(attempted) < _AI_RETRY_AFTER


def _generate(dataset: Dataset, llm: LLMClient | None) -> dict:
    with QueryEngine(
        stored_path(dataset),
        max_rows=settings.query_max_rows,
        timeout_seconds=settings.query_timeout_seconds,
        memory_limit=settings.query_memory_limit,
    ) as engine:
        if llm is not None:
            try:
                questions = generate_ai_questions(engine, llm, settings.starter_question_count, notes_for_ai(dataset.health))
            except LLMError:
                questions = []
            if len(questions) >= _MIN_AI_QUESTIONS:
                return {"source": "ai", "questions": questions, "generated_at": _now().isoformat()}
        return {
            "source": "basic",
            "questions": basic_questions(engine, settings.starter_question_count),
            "generated_at": _now().isoformat(),
            "ai_attempted_at": _now().isoformat() if llm is not None else None,
        }


def _starter_response(stored: dict) -> StarterQuestions:
    notice = None
    if stored["source"] == "basic" and stored.get("ai_attempted_at"):
        notice = "The AI couldn't suggest questions just now, so these are basic suggestions."
    return StarterQuestions(source=stored["source"], questions=stored["questions"], notice=notice)


def _ensure(db: Session, dataset: Dataset, llm: LLMClient | None, force: bool) -> StarterQuestions:
    if not force and _usable(dataset.starter_questions, llm):
        return _starter_response(dataset.starter_questions)
    if not stored_path(dataset).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored file is missing from disk.")
    try:
        stored = _generate(dataset, llm)
    except QueryError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    dataset.starter_questions = stored
    db.commit()
    return _starter_response(stored)


@router.get("/{dataset_id}/starter-questions", response_model=StarterQuestions)
def get_starter_questions(
    dataset_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    llm: LLMClient | None = Depends(get_llm_or_none),
):
    return _ensure(db, get_owned_dataset(db, user, dataset_id), llm, force=False)


@router.post("/{dataset_id}/starter-questions/refresh", response_model=StarterQuestions)
def refresh_starter_questions(
    dataset_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    llm: LLMClient | None = Depends(get_llm_or_none),
):
    return _ensure(db, get_owned_dataset(db, user, dataset_id), llm, force=True)
