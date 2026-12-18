"""Test setup: an in-memory SQLite database and a temporary upload folder.

The real app uses PostgreSQL; these tests use SQLite so they run anywhere
without a database server. See README "Known limitations".
"""
import os

# Must be set BEFORE the app is imported, because settings are read at import time.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-definitely-longer-than-32-chars"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core import database  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.jobs import InlineJobRunner, get_job_runner  # noqa: E402
from app.services.progress import progress_broker  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    # Background jobs open their own sessions: point them at the test database, and run
    # jobs inline so a test can check the finished result right after asking.
    monkeypatch.setattr(database, "SessionLocal", TestingSession)
    app.dependency_overrides[get_job_runner] = lambda: InlineJobRunner()
    progress_broker.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def make_user(client, email="student@example.com", password="correct-horse-battery"):
    """Register + log in. Returns the Authorization headers for that user."""
    client.post("/api/auth/register", json={"email": email, "password": password})
    token = client.post("/api/auth/login", json={"email": email, "password": password}).json()[
        "access_token"
    ]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def auth_headers(client):
    return make_user(client)
