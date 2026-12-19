from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class StepOut(BaseModel):
    type: str  # "query" | "retry" | "chart" | "answer"
    detail: str
    sql: str | None = None


class ExchangeOut(BaseModel):
    """One question and its (possibly still in progress) answer."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    dataset_id: int
    question: str
    status: str  # "running" | "answered" | "failed"
    answer: str | None
    # True only if the answer is backed by a query that actually ran
    grounded: bool
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    chart: dict[str, Any] | None  # {"type", "spec" (Vega-Lite), "note"}
    steps: list[StepOut]
    # Result of "Verify this answer" (None until requested). Its "status" is
    # running | match | differs | inconclusive | failed
    verification: dict[str, Any] | None = None
    failures: int
    error: str | None  # provider/system problem, as opposed to "the AI couldn't answer"
    created_at: datetime
    finished_at: datetime | None


class AssistantStatus(BaseModel):
    configured: bool
    provider: str | None = None
    model: str | None = None


class StarterQuestions(BaseModel):
    source: str  # "ai" | "basic"
    questions: list[str]
    notice: str | None = None  # e.g. "The AI wasn't available, so these are basic suggestions."
