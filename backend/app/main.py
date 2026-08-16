import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import api_router
from app.config import settings
from app.db import ping
from app.ingest.parsers import SUPPORTED_EXTENSIONS, UnsupportedFormat
from app.llm import LLMError, MissingAPIKey, get_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
)
log = logging.getLogger("app")


def _validate_models() -> None:
    """Warn early if a configured model cannot enforce structured outputs.

    Failing here would be worse than warning: the app is still usable for
    browsing, and the real error surfaces with better context at call time.
    """
    if not settings.openrouter_api_key:
        log.warning(
            "OPENROUTER_API_KEY is not set. Ingestion, generation, and grading "
            "will fail until you add it to .env."
        )
        return
    if not settings.validate_models_on_startup:
        return

    try:
        supported = get_client().models_supporting_structured_output()
    except Exception as exc:
        log.warning("Could not verify model capabilities with OpenRouter: %s", exc)
        return

    for label, model in (
        ("generation", settings.openrouter_model_generation),
        ("judge", settings.openrouter_model_judge),
        ("extraction", settings.openrouter_model_extraction),
    ):
        if model not in supported:
            log.warning(
                "Model %r (configured as %s) is not listed as supporting strict "
                "structured outputs. Generation may fail or return loose JSON. "
                "Pick one from https://openrouter.ai/models?supported_parameters="
                "structured_outputs",
                model,
                label,
            )
        else:
            log.info("Model %s -> %s", label, model)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        ping()
        log.info("Database connection OK")
    except Exception as exc:
        log.error("Database is not reachable: %s", exc)
    _validate_models()
    yield


app = FastAPI(
    title="Spaced Repetition Study App",
    version="0.1.0",
    description=(
        "Turns uploaded course material into flashcards, quizzes, matching games, "
        "and an LLM-graded learn mode, scheduled per concept with FSRS 6."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(MissingAPIKey)
async def missing_key_handler(_request: Request, exc: MissingAPIKey) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(LLMError)
async def llm_error_handler(_request: Request, exc: LLMError) -> JSONResponse:
    log.error("LLM error: %s", exc)
    return JSONResponse(
        status_code=502,
        content={"detail": f"The language model request failed: {exc}"},
    )


@app.exception_handler(UnsupportedFormat)
async def unsupported_format_handler(_request: Request, exc: UnsupportedFormat) -> JSONResponse:
    return JSONResponse(status_code=415, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict:
    database_ok = True
    try:
        ping()
    except Exception:
        database_ok = False
    return {
        "status": "ok" if database_ok else "degraded",
        "database": database_ok,
        "openrouter_key_configured": bool(settings.openrouter_api_key),
        "supported_extensions": list(SUPPORTED_EXTENSIONS),
        "models": {
            "generation": settings.openrouter_model_generation,
            "judge": settings.openrouter_model_judge,
            "extraction": settings.openrouter_model_extraction,
            "embedding": settings.openrouter_model_embedding,
        },
    }


app.include_router(api_router)
