import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter

router = APIRouter(prefix="/api/themes", tags=["themes"])

# Themes are authored in the frontend (they are CSS) and exported here by
# `npm run themes:export`, so the palettes have exactly one source of truth.
THEMES_FILE = Path(__file__).resolve().parent.parent / "data" / "themes.json"


@lru_cache(maxsize=1)
def _load() -> list[dict]:
    if not THEMES_FILE.exists():
        return []
    with THEMES_FILE.open(encoding="utf-8") as fh:
        return json.load(fh)


@router.get("")
def list_themes() -> dict:
    themes = _load()
    moods = sorted({m for t in themes for m in t.get("moods", [])})
    return {
        "themes": themes,
        "moods": moods,
        "count": len(themes),
    }
