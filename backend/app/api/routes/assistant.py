from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.config import settings
from app.models.user import User
from app.schemas.chat import AssistantStatus
from app.services.llm_client import llm_is_configured

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.get("/status", response_model=AssistantStatus)
def assistant_status(_: User = Depends(get_current_user)):
    """Lets the UI show a setup hint instead of a broken question box."""
    if not llm_is_configured(settings):
        return AssistantStatus(configured=False)
    return AssistantStatus(
        configured=True, provider=settings.llm_provider.lower(), model=settings.llm_model.strip()
    )
