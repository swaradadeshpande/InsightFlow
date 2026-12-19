"""Asking questions (as background jobs), reading the chat history, and streaming progress."""
import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_llm, get_owned_dataset, stored_path
from app.core import database
from app.core.config import settings
from app.core.database import get_db
from app.models.chat import ChatExchange
from app.models.user import User
from app.schemas.chat import AskIn, ExchangeOut
from app.services.jobs import JobRunner, get_job_runner
from app.services.llm_client import LLMClient
from app.services.progress import progress_broker
from app.services.question_job import run_question_job
from app.services.verify_job import run_verification_job

router = APIRouter(tags=["chat"])

# A question still "running" after this long is treated as dead (it won't block new questions)
_STALE_AFTER = timedelta(minutes=5)
_STREAM_MAX_SECONDS = 300
_POLL_SECONDS = 0.25


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)  # SQLite drops the timezone


def _get_owned_exchange(db: Session, user: User, exchange_id: int) -> ChatExchange:
    exchange = db.get(ChatExchange, exchange_id)
    if exchange is None or exchange.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found.")
    return exchange


@router.post("/datasets/{dataset_id}/ask", response_model=ExchangeOut, status_code=status.HTTP_202_ACCEPTED)
def ask_dataset(
    dataset_id: int,
    payload: AskIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    llm: LLMClient = Depends(get_llm),
    runner: JobRunner = Depends(get_job_runner),
):
    """Start answering a question in the background. Returns immediately with the new (running)
    question; follow its progress at /api/exchanges/{id}/events or fetch it again later."""
    dataset = get_owned_dataset(db, user, dataset_id)
    if not stored_path(dataset).exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored file is missing from disk.")

    # One question at a time per dataset: keeps costs predictable and the chat in order
    now = datetime.now(timezone.utc)
    for running in db.scalars(
        select(ChatExchange).where(ChatExchange.dataset_id == dataset.id, ChatExchange.status == "running")
    ):
        if now - _aware(running.created_at) < _STALE_AFTER:
            raise HTTPException(status.HTTP_409_CONFLICT, "A question is already being answered. Please wait for it to finish.")
        running.status, running.error, running.finished_at = "failed", "This question timed out.", now

    exchange = ChatExchange(owner_id=user.id, dataset_id=dataset.id, question=payload.question.strip())
    exchange.columns, exchange.rows, exchange.steps = [], [], []
    exchange.grounded = exchange.truncated = False
    exchange.failures = 0
    db.add(exchange)
    db.commit()
    db.refresh(exchange)

    snapshot = ExchangeOut.model_validate(exchange)  # taken BEFORE the job can change anything
    progress_broker.start(exchange.id)
    runner.submit(run_question_job, exchange.id, llm)
    return snapshot


@router.post("/exchanges/{exchange_id}/verify", response_model=ExchangeOut, status_code=status.HTTP_202_ACCEPTED)
def verify_exchange(
    exchange_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    llm: LLMClient = Depends(get_llm),
    runner: JobRunner = Depends(get_job_runner),
):
    """Start "Verify this answer": work it out a second way and compare. Runs in the background; follow it
    at /api/exchanges/{id}/events like a question."""
    exchange = _get_owned_exchange(db, user, exchange_id)
    if exchange.status != "answered" or not exchange.grounded or not exchange.sql or not exchange.columns:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "There is nothing to verify: this answer isn't based on a query result.")

    current = exchange.verification or {}
    if exchange.verification_status == "running":
        started = current.get("started_at")
        if started and _now() - datetime.fromisoformat(started) < _STALE_AFTER:
            raise HTTPException(status.HTTP_409_CONFLICT, "This answer is already being checked.")

    exchange.verification = {"status": "running", "started_at": _now().isoformat()}
    exchange.verification_status = "running"
    db.commit()
    db.refresh(exchange)
    snapshot = ExchangeOut.model_validate(exchange)
    progress_broker.start(exchange.id)
    runner.submit(run_verification_job, exchange.id, llm)
    return snapshot


@router.get("/datasets/{dataset_id}/chat", response_model=list[ExchangeOut])
def get_chat(dataset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The most recent questions for this dataset, oldest first."""
    dataset = get_owned_dataset(db, user, dataset_id)
    recent = db.scalars(
        select(ChatExchange)
        .where(ChatExchange.dataset_id == dataset.id)
        .order_by(ChatExchange.id.desc())
        .limit(settings.chat_list_limit)
    ).all()
    return list(reversed(recent))


@router.delete("/datasets/{dataset_id}/chat", status_code=status.HTTP_204_NO_CONTENT)
def clear_chat(dataset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    dataset = get_owned_dataset(db, user, dataset_id)
    for exchange in db.scalars(select(ChatExchange).where(ChatExchange.dataset_id == dataset.id)):
        db.delete(exchange)
    db.commit()


@router.get("/exchanges/{exchange_id}", response_model=ExchangeOut)
def get_exchange(exchange_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _get_owned_exchange(db, user, exchange_id)


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _load_exchange_json(exchange_id: int) -> dict | None:
    db = database.SessionLocal()
    try:
        exchange = db.get(ChatExchange, exchange_id)
        return ExchangeOut.model_validate(exchange).model_dump(mode="json") if exchange else None
    finally:
        db.close()


@router.get("/exchanges/{exchange_id}/events")
async def exchange_events(
    exchange_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Server-Sent Events: "progress" messages while the question is being answered, then one
    "done" event carrying the finished question. Connecting late replays earlier progress."""
    _get_owned_exchange(db, user, exchange_id)
    db.close()  # don't hold a database connection open for the whole stream

    async def stream():
        sent, ticks = 0, 0
        deadline = time.monotonic() + _STREAM_MAX_SECONDS
        while True:
            events, finished, known = progress_broker.read(exchange_id, sent)
            for event in events:
                yield _sse("progress", event)
                sent += 1
                ticks = 0
            if finished or not known:
                break
            if time.monotonic() > deadline:
                yield _sse("timeout", {"message": "Still working. Reload to check the result."})
                return
            ticks += 1
            if ticks % 60 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(_POLL_SECONDS)

        payload = await run_in_threadpool(_load_exchange_json, exchange_id)
        yield _sse("done", payload)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
