from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class DatasetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_filename: str
    file_type: str
    size_bytes: int
    row_count: int
    column_count: int
    created_at: datetime


class DatasetDetail(DatasetOut):
    profile: dict[str, Any]
    health: dict[str, Any] | None = None


class PreviewOut(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    total_rows: int
    shown_rows: int
