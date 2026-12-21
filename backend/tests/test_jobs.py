import threading
import time

from app.services import jobs
from app.services.jobs import InlineJobRunner, ThreadPoolJobRunner, get_job_runner, shutdown_job_runner


def test_inline_runner_runs_the_job_immediately_in_the_same_thread():
    seen = []
    InlineJobRunner().submit(lambda x: seen.append((x, threading.current_thread().name)), 7)
    assert seen == [(7, threading.current_thread().name)]


def test_thread_pool_runner_returns_at_once_and_runs_the_job_on_another_thread():
    started, release, ran_on = threading.Event(), threading.Event(), []

    def slow_job():
        ran_on.append(threading.current_thread().name)
        started.set()
        release.wait(5)

    runner = ThreadPoolJobRunner(workers=2)
    before = time.monotonic()
    runner.submit(slow_job)
    assert time.monotonic() - before < 0.5  # submit did not wait for the job
    assert started.wait(5)
    assert ran_on[0].startswith("job") and ran_on[0] != threading.current_thread().name
    release.set()
    runner.shutdown()


def test_a_crashing_job_does_not_break_the_runner(caplog):
    done = threading.Event()
    runner = ThreadPoolJobRunner(workers=1)

    def crash():
        raise RuntimeError("boom")

    runner.submit(crash)
    runner.submit(done.set)  # the same single worker must still pick up the next job
    assert done.wait(5)
    assert "Background job crashed" in caplog.text
    runner.shutdown()


def test_the_pool_never_runs_more_jobs_at_once_than_it_has_workers():
    running, peak, lock, release = 0, 0, threading.Lock(), threading.Event()
    finished = threading.Semaphore(0)

    def job():
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        release.wait(5)
        with lock:
            running -= 1
        finished.release()

    runner = ThreadPoolJobRunner(workers=2)
    for _ in range(5):
        runner.submit(job)
    time.sleep(0.3)
    assert peak == 2  # the other three are waiting their turn
    release.set()
    for _ in range(5):
        assert finished.acquire(timeout=5)
    runner.shutdown()


def test_get_job_runner_is_created_once_and_can_be_shut_down(monkeypatch):
    monkeypatch.setattr(jobs, "_runner", None)
    first = get_job_runner()
    assert isinstance(first, ThreadPoolJobRunner) and get_job_runner() is first
    shutdown_job_runner()
    assert jobs._runner is None
    shutdown_job_runner()  # shutting down twice is harmless
