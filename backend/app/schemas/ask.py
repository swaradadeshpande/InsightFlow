from typing import Any

from pydantic import BaseModel, Field


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class StepOut(BaseModel):
    type: str  # "query" | "retry" | "answer"
    detail: str
    sql: str | None = None


class AskOut(BaseModel):
    question: str
    status: str  # "answered" | "failed"
    answer: str
    # True only if the answer is backed by a query that actually ran
    grounded: bool
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    steps: list[StepOut]
    failures: int


class AssistantStatus(BaseModel):
    configured: bool
    provider: str | None = None
    model: str | None = None
