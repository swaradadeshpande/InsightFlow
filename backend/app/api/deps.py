"""Shared FastAPI dependencies."""
from pathlib import Path

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.dataset import Dataset
from app.models.user import User
from app.services.llm_client import LLMClient, LLMNotConfigured, build_llm_client

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not logged in, or your session has expired.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        raise unauthorized
    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


def get_llm() -> LLMClient:
    """The AI client. Tests replace this with a fake one."""
    try:
        return build_llm_client(settings)
    except LLMNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))


def get_owned_dataset(db: Session, user: User, dataset_id: int) -> Dataset:
    """Load a dataset, but only if it belongs to this user.

    Someone else's dataset returns 404 (not 403) so ids can't be probed.
    """
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found.")
    return dataset


def stored_path(dataset: Dataset) -> Path:
    return settings.upload_path / dataset.stored_filename


def get_llm_or_none() -> LLMClient | None:
    """Like get_llm, but returns None instead of failing when the AI isn't set up (for optional AI features)."""
    try:
        return build_llm_client(settings)
    except LLMNotConfigured:
        return None
