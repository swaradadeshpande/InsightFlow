from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.models.dataset import Dataset
from app.models.user import User
from app.schemas.dataset import DatasetDetail, DatasetOut, PreviewOut
from app.services.file_storage import UploadError, save_upload
from app.services.profiling import ProfilingError, profile_csv, to_py

router = APIRouter(prefix="/datasets", tags=["datasets"])


def _get_owned_dataset(db: Session, user: User, dataset_id: int) -> Dataset:
    """Load a dataset, but only if it belongs to this user.

    Someone else's dataset returns 404 (not 403) so ids can't be probed.
    """
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found.")
    return dataset


def _stored_path(dataset: Dataset) -> Path:
    return settings.upload_path / dataset.stored_filename


@router.post("", response_model=DatasetDetail, status_code=status.HTTP_201_CREATED)
def upload_dataset(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # A plain "def" route: FastAPI runs it in a worker thread, so reading and
    # profiling a big file doesn't freeze the server for everyone else.
    try:
        stored = save_upload(file, settings.upload_path, settings.max_upload_mb * 1024 * 1024)
    except UploadError as exc:
        raise HTTPException(exc.status_code, exc.message)

    path = settings.upload_path / stored.stored_filename
    try:
        profile = profile_csv(path)
    except ProfilingError as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    except Exception:
        path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not analyse this file.")

    dataset = Dataset(
        owner_id=user.id,
        original_filename=stored.original_filename,
        stored_filename=stored.stored_filename,
        file_type=stored.file_type,
        size_bytes=stored.size_bytes,
        row_count=profile["row_count"],
        column_count=profile["column_count"],
        profile=profile,
    )
    db.add(dataset)
    try:
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    db.refresh(dataset)
    return dataset


@router.get("", response_model=list[DatasetOut])
def list_datasets(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = select(Dataset).where(Dataset.owner_id == user.id).order_by(Dataset.created_at.desc())
    return db.scalars(query).all()


@router.get("/{dataset_id}", response_model=DatasetDetail)
def get_dataset(
    dataset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    return _get_owned_dataset(db, user, dataset_id)


@router.get("/{dataset_id}/preview", response_model=PreviewOut)
def preview_dataset(
    dataset_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    dataset = _get_owned_dataset(db, user, dataset_id)
    path = _stored_path(dataset)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored file is missing from disk.")

    frame = pd.read_csv(path, nrows=limit, low_memory=False)
    rows = [[to_py(v) for v in record] for record in frame.itertuples(index=False, name=None)]
    return PreviewOut(
        columns=[str(c) for c in frame.columns],
        rows=rows,
        total_rows=dataset.row_count,
        shown_rows=len(rows),
    )


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    dataset_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    dataset = _get_owned_dataset(db, user, dataset_id)
    path = _stored_path(dataset)
    db.delete(dataset)
    db.commit()
    path.unlink(missing_ok=True)
