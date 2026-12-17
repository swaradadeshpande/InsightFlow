from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import assistant, auth, datasets
from app.core.config import settings

app = FastAPI(
    title="InsightFlow API",
    description="Phase 2: accounts, uploads, data profiling and an AI analyst that answers questions with SQL.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,  # we use a Bearer token header, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)

api = APIRouter(prefix="/api")
api.include_router(auth.router)
api.include_router(assistant.router)
api.include_router(datasets.router)


@api.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}


app.include_router(api)
