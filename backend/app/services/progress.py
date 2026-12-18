"""Live progress for background jobs.

While a question is being answered, the job publishes short status events
("Writing a query...", "Running the query...") here. The /events endpoint reads them and
streams them to the browser.

Honest limits: this lives in the memory of ONE server process. It works with a single
`uvicorn` process (what you run in development). If you ever run several worker processes,
or move jobs to Celery/Redis, this broker has to move to something shared (e.g. Redis pub/sub).
"""
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

MAX_JOBS_REMEMBERED = 200


@dataclass
class _Job:
    events: list[dict] = field(default_factory=list)
    finished: bool = False


class ProgressBroker:
    def __init__(self) -> None:
        self._jobs: "OrderedDict[int, _Job]" = OrderedDict()
        self._lock = threading.Lock()

    def start(self, job_id: int) -> None:
        with self._lock:
            self._jobs[job_id] = _Job()
            self._evict()

    def publish(self, job_id: int, stage: str, message: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.events.append({"stage": stage, "message": message})

    def finish(self, job_id: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.finished = True

    def read(self, job_id: int, start: int) -> tuple[list[dict], bool, bool]:
        """Return (new events from index `start`, finished?, known?).

        "known" is False if this process has no record of the job (for example it finished
        long ago, or the server was restarted since).
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return [], True, False
            return list(job.events[start:]), job.finished, True

    def clear(self) -> None:
        with self._lock:
            self._jobs.clear()

    def _evict(self) -> None:
        while len(self._jobs) > MAX_JOBS_REMEMBERED:
            oldest_finished = next((k for k, j in self._jobs.items() if j.finished), None)
            self._jobs.pop(oldest_finished if oldest_finished is not None else next(iter(self._jobs)))


progress_broker = ProgressBroker()
