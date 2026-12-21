"""Running work in the background, behind a small interface.

The API route only knows `JobRunner.submit(function, *args)`. Today that is a small pool of
threads inside the server process. Later it could be Celery + Redis without touching the routes.

Design note: the original plan said "FastAPI BackgroundTasks". This thread pool does the same
job (runs after the response is sent) but lets us cap how many questions run at once and keeps
slow jobs from occupying the web server's own request threads.

Honest limit: jobs live in this process. If the server restarts mid-question, that question is
lost (it is marked as failed on the next start, see main.py).
"""
import logging
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable

from app.core.config import settings

logger = logging.getLogger(__name__)


class JobRunner(ABC):
    @abstractmethod
    def submit(self, fn: Callable[..., None], *args) -> None:
        """Start fn(*args) in the background and return immediately."""

    def shutdown(self) -> None:  # noqa: B027 (optional cleanup: doing nothing is the right default)
        pass


class ThreadPoolJobRunner(JobRunner):
    def __init__(self, workers: int):
        self._pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="job")

    def submit(self, fn: Callable[..., None], *args) -> None:
        self._pool.submit(self._run_safely, fn, *args)

    @staticmethod
    def _run_safely(fn: Callable[..., None], *args) -> None:
        try:
            fn(*args)
        except Exception:  # a job must never crash its worker thread silently
            logger.exception("Background job crashed")

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class InlineJobRunner(JobRunner):
    """Runs the job immediately, in the same thread. Used by tests so results are predictable."""

    def submit(self, fn: Callable[..., None], *args) -> None:
        fn(*args)


_runner: JobRunner | None = None


def get_job_runner() -> JobRunner:
    """FastAPI dependency (tests replace it with InlineJobRunner)."""
    global _runner
    if _runner is None:
        _runner = ThreadPoolJobRunner(settings.job_workers)
    return _runner


def shutdown_job_runner() -> None:
    global _runner
    if _runner is not None:
        _runner.shutdown()
        _runner = None
