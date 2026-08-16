from fastapi import APIRouter

from app.api import concepts, sessions, sources, study_sets, themes

api_router = APIRouter()
api_router.include_router(study_sets.router)
api_router.include_router(sources.router)
api_router.include_router(concepts.router)
api_router.include_router(sessions.router)
api_router.include_router(themes.router)

__all__ = ["api_router"]
