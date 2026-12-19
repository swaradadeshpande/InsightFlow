from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ChatExchange(Base):
    """One question and its answer. It is also the record of the background job that answers it:
    a new row starts as status "running" and is updated when the job finishes.
    """

    __tablename__ = "chat_exchanges"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)

    question: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default="running")  # running | answered | failed

    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    grounded: Mapped[bool] = mapped_column(Boolean, default=False)
    sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    columns: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    # {"type": "bar", "spec": <Vega-Lite spec>, "note": str | None}, or None
    chart: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    # "Verify" results: the answer re-computed a second way and compared. None until requested.
    verification: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Copy of verification["status"] kept in its own column so "which checks are still running?" is a simple query
    verification_status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    # Problems that aren't "the AI couldn't answer": provider down, bad key, crashes
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
