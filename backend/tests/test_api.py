"""API surface checks that do not need a database.

The route contract test is the cheap guard against a rename quietly breaking the
frontend, since the client calls these paths as string literals.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app

# Every endpoint the spec promises, as (method, path).
SPEC_ROUTES = [
    ("GET", "/api/health"),
    ("GET", "/api/themes"),
    ("GET", "/api/study-sets"),
    ("POST", "/api/study-sets"),
    ("GET", "/api/study-sets/{study_set_id}"),
    ("PATCH", "/api/study-sets/{study_set_id}"),
    ("DELETE", "/api/study-sets/{study_set_id}"),
    ("POST", "/api/study-sets/{study_set_id}/sources"),
    ("POST", "/api/study-sets/{study_set_id}/sources/text"),
    ("GET", "/api/sources/{source_id}"),
    ("DELETE", "/api/sources/{source_id}"),
    ("GET", "/api/study-sets/{study_set_id}/concepts"),
    ("PATCH", "/api/concepts/{concept_id}"),
    ("POST", "/api/concepts/merge"),
    ("POST", "/api/study-sets/{study_set_id}/sessions"),
    ("GET", "/api/sessions/{session_id}/next"),
    ("POST", "/api/sessions/{session_id}/attempts"),
    ("POST", "/api/sessions/{session_id}/finish"),
    ("GET", "/api/study-sets/{study_set_id}/stats"),
    ("GET", "/api/jobs/{job_id}"),
]

# Token contract every theme must fill; mirrors TOKEN_NAMES in the frontend.
REQUIRED_TOKENS = {
    "bg",
    "bg-elevated",
    "bg-inset",
    "fg",
    "fg-muted",
    "fg-subtle",
    "border",
    "border-strong",
    "accent",
    "accent-fg",
    "accent-muted",
    "success",
    "warning",
    "danger",
    "info",
    "code-keyword",
    "code-string",
    "code-number",
}


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Not used as a context manager on purpose: the lifespan hook pings the
    # database and OpenRouter, neither of which belongs in a unit test.
    return TestClient(app)


@pytest.mark.parametrize(("method", "path"), SPEC_ROUTES)
def test_documented_route_exists(client, method, path):
    spec = client.get("/openapi.json").json()
    assert path in spec["paths"], f"{path} is missing from the API"
    assert method.lower() in spec["paths"][path], f"{method} {path} is missing"


def test_health_reports_configuration(client):
    body = client.get("/api/health").json()
    assert body["status"] in {"ok", "degraded"}
    assert ".pdf" in body["supported_extensions"]
    assert set(body["models"]) == {"generation", "judge", "extraction", "embedding"}
    assert isinstance(body["openrouter_key_configured"], bool)


def test_themes_endpoint_serves_the_exported_registry(client):
    body = client.get("/api/themes").json()
    assert body["count"] == len(body["themes"]) >= 13
    ids = [t["id"] for t in body["themes"]]
    assert len(set(ids)) == len(ids)
    assert {t["appearance"] for t in body["themes"]} == {"light", "dark"}


def test_every_theme_fills_the_token_contract(client):
    for theme in client.get("/api/themes").json()["themes"]:
        missing = REQUIRED_TOKENS - set(theme["tokens"])
        assert not missing, f"{theme['id']} is missing {sorted(missing)}"
        for name, value in theme["tokens"].items():
            assert value.startswith("#"), f"{theme['id']}.{name} is not a hex colour"


def test_themes_expose_the_mood_filter(client):
    body = client.get("/api/themes").json()
    assert body["moods"] == sorted(body["moods"])
    assert set(body["moods"]) >= {"calm", "focus", "high-contrast", "soft", "vivid"}
    for theme in body["themes"]:
        assert theme["moods"], f"{theme['id']} has no mood tags"
        assert set(theme["moods"]) <= set(body["moods"])


def test_excluded_brown_themes_are_absent(client):
    """Gruvbox, Solarized, and Zenburn stay out; Monokai Dark is an allowed exception."""
    ids = " ".join(t["id"] for t in client.get("/api/themes").json()["themes"])
    for banned in ("gruvbox", "solarized", "zenburn"):
        assert banned not in ids
    assert "monokai-dark" in ids


def test_unknown_route_is_a_404(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_malformed_uuid_is_rejected_before_touching_the_database(client):
    assert client.get("/api/jobs/not-a-uuid").status_code == 422
