"""Application settings, loaded from the .env file in the backend folder."""
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ folder (config.py -> core -> app -> backend)
BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # No defaults for these two on purpose: a missing secret should stop the app
    # from starting instead of silently running with something guessable.
    database_url: str
    secret_key: str

    access_token_expire_minutes: int = 60
    max_upload_mb: int = 25
    upload_dir: str = "storage/uploads"
    cors_origins: str = "http://localhost:5173"

    # --- AI assistant (Phase 2). Empty means "not configured": the rest of the app
    # still works, and asking a question returns a clear "not configured" message.
    llm_provider: str = ""  # "anthropic" or "gemini"
    llm_api_key: str = ""
    llm_model: str = ""  # no default on purpose: model names change often
    llm_timeout_seconds: int = 60

    # --- Agent and query limits
    agent_max_retries: int = 3  # failed attempts the agent may recover from
    agent_max_steps: int = 8  # hard cap on AI calls per question (also caps cost)
    llm_result_rows: int = 20  # max rows of a query result shown to the AI
    query_timeout_seconds: int = 15
    query_max_rows: int = 500  # max rows returned to the browser per query
    query_memory_limit: str = "512MB"

    # --- Background jobs and chat (Phase 3)
    job_workers: int = 4  # how many questions can be answered at the same time
    chat_memory_exchanges: int = 5  # earlier questions the AI is reminded of (for follow-ups)
    chat_list_limit: int = 20  # how many past questions the chat page loads

    # --- Data health, verify mode, starter questions (Phase 4)
    health_timeout_seconds: int = 30  # per health-check query (they scan the whole table)
    starter_question_count: int = 6

    @field_validator("secret_key")
    @classmethod
    def secret_key_must_be_long(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 characters. Generate one with: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        return value

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        return path if path.is_absolute() else BASE_DIR / path

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
