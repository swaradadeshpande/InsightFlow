from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    # What the user called the file (display only, never used as a path)
    original_filename: Mapped[str] = mapped_column(String(255))
    # The generated name of the normalised CSV copy inside the upload folder
    stored_filename: Mapped[str] = mapped_column(String(100), unique=True)
    # "csv" or "xlsx": what the user uploaded. The stored copy is always CSV.
    file_type: Mapped[str] = mapped_column(String(10))
    size_bytes: Mapped[int] = mapped_column(BigInteger)

    row_count: Mapped[int] = mapped_column()
    column_count: Mapped[int] = mapped_column()
    # Column names, types, null counts, stats and sample rows (see services/profiling.py)
    profile: Mapped[dict] = mapped_column(JSON)

    # Automatic data health report (see services/health.py). None until first computed.
    health: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Suggested questions: {"source": "ai" | "basic", "questions": [...], ...}. None until first requested.
    starter_questions: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    owner = relationship("User", back_populates="datasets")
    # Deleting a dataset also deletes its chat history
    exchanges = relationship("ChatExchange", cascade="all, delete-orphan")
