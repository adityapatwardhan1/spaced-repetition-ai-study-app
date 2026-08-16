from functools import lru_cache
from uuid import UUID

from pydantic_settings import BaseSettings, SettingsConfigDict

# The app is single-user, but every row carries a user_id so that adding real
# auth later is a middleware change rather than a migration.
SINGLETON_USER_ID = UUID("00000000-0000-0000-0000-000000000001")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+psycopg://study:study@localhost:5433/study"
    storage_dir: str = "./storage"
    max_upload_mb: int = 100
    cors_origins: str = "http://localhost:5173,http://localhost:4173"

    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model_generation: str = "google/gemma-4-26b-a4b-it:free"
    openrouter_model_judge: str = "google/gemma-4-26b-a4b-it:free"
    openrouter_model_extraction: str = "google/gemma-4-26b-a4b-it:free"
    openrouter_model_embedding: str = "openai/text-embedding-3-small"
    openrouter_app_title: str = "Spaced Repetition Study App"

    # Must match the halfvec(N) column type everywhere; changing it requires a migration.
    embedding_dimensions: int = 1536
    embedding_batch_size: int = 96

    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 3
    validate_models_on_startup: bool = True

    fsrs_desired_retention: float = 0.9
    fsrs_maximum_interval: int = 365

    # Retrieval — defaults stay lean so free / weaker OpenRouter models
    # (short context, weaker mid-prompt attention) still see useful grounding.
    retrieval_top_k: int = 4
    retrieval_min_score: float = 0.3
    grounding_max_chars: int = 3500
    grounding_max_chars_per_chunk: int = 900
    notes_weight_boost: float = 1.25
    hnsw_ef_search: int = 100

    # OCR — handwritten notes and scanned pages
    ocr_engine: str = "auto"  # auto | tesseract | vision
    openrouter_model_ocr: str = "google/gemini-2.5-flash"
    ocr_confidence_warn_below: float = 0.55
    ocr_dpi: int = 200

    # Dedupe thresholds
    concept_merge_similarity: float = 0.88
    item_duplicate_similarity: float = 0.93

    worker_poll_seconds: float = 2.0
    worker_max_attempts: int = 3

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
