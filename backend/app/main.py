import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import assistant, auth, chat, datasets, insights
from app.core.config import settings
from app.services.jobs import shutdown_job_runner
from app.services.question_job import mark_orphaned_jobs_failed

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        stuck = mark_orphaned_jobs_failed()
        if stuck:
            logger.warning("Marked %s unfinished question(s) as failed after a restart.", stuck)
    except Exception:
        logger.warning("Could not check for unfinished questions. Did you run `alembic upgrade head`?")
    yield
    shutdown_job_runner()

app = FastAPI(
    lifespan=lifespan,
    title="InsightFlow API",
    description="Phase 4: accounts, uploads with a data health check, an AI analyst answering with SQL and charts as background jobs, verify mode, starter questions and saved chat history.",
    version="0.4.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,  # we use a Bearer token header, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)

api = APIRouter(prefix="/api")
api.include_router(auth.router)
api.include_router(assistant.router)
api.include_router(datasets.router)
api.include_router(insights.router)
api.include_router(chat.router)


@api.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}


app.include_router(api)
