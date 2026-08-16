"""Compact grounding for free / weaker OpenRouter models.

Free models (e.g. Nemotron) choke on long prompts and ignore mid-context
instructions. These tests pin a short, high-signal grounding contract:
tight total budget, per-chunk caps, evidence preference, and shared use
by generation and judging.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.retrieval import ScoredChunk, format_grounding, pack_grounding


def _chunk(text: str, *, heading: str = "Section", page: int | None = 1):
    return SimpleNamespace(
        id=uuid4(),
        text=text,
        meta={"heading_path": [heading], "page": page},
    )


def _scored(text: str, score: float = 1.0, *, from_evidence: bool = False, **meta):
    return ScoredChunk(chunk=_chunk(text, **meta), score=score, from_evidence=from_evidence)


# ------------------------------------------------------------------- packing


def test_default_grounding_budget_is_lean_enough_for_free_models():
    from app.config import Settings

    cfg = Settings()
    assert cfg.grounding_max_chars <= 4000
    assert cfg.grounding_max_chars_per_chunk <= 1000
    assert cfg.retrieval_top_k <= 4


def test_format_grounding_never_exceeds_the_total_budget():
    chunks = [
        _scored("A" * 2000, score=3.0, from_evidence=True),
        _scored("B" * 2000, score=2.0),
        _scored("C" * 2000, score=1.0),
    ]
    rendered = format_grounding(chunks, max_chars=1200)
    assert len(rendered) <= 1200


def test_format_grounding_caps_each_chunk():
    long = "word " * 500
    rendered = format_grounding(
        [_scored(long, from_evidence=True)],
        max_chars=5000,
        max_chars_per_chunk=200,
    )
    # Body alone must respect the per-chunk cap; label is allowed on top.
    body = rendered.split("\n", 1)[1]
    assert len(body) <= 200


def test_format_grounding_keeps_highest_ranked_chunks_under_a_tight_budget():
    chunks = [
        _scored("EVIDENCE PASSAGE about Bayes.", score=3.0, from_evidence=True, heading="Bayes"),
        _scored("Low signal fluff " * 40, score=0.2, heading="Noise"),
        _scored("Related math " * 40, score=0.9, heading="Math"),
    ]
    rendered = format_grounding(chunks, max_chars=180, max_chars_per_chunk=80)
    assert "EVIDENCE PASSAGE" in rendered
    # With a tiny budget the lowest-ranked chunk must be dropped entirely.
    assert "Low signal fluff" not in rendered


def test_format_grounding_collapses_whitespace():
    messy = "Line one.\n\n\nLine   two.\t\tDone."
    rendered = format_grounding([_scored(messy)], max_chars=500)
    assert "\n\n\n" not in rendered
    assert "  " not in rendered.split("\n", 1)[1]


def test_format_grounding_truncates_on_a_word_boundary():
    text = "alpha beta gamma delta epsilon zeta eta theta"
    rendered = format_grounding(
        [_scored(text)],
        max_chars=500,
        max_chars_per_chunk=28,
    )
    body = rendered.split("\n", 1)[1]
    assert not body.endswith("alph")  # no mid-word cut
    assert "alpha" in body


def test_pack_grounding_drops_low_score_non_evidence():
    chunks = [
        _scored("Must keep", score=2.0, from_evidence=True),
        _scored("Barely related", score=0.15),
        _scored("Solid neighbour", score=0.75),
    ]
    packed = pack_grounding(chunks, min_score=0.3)
    texts = [p.chunk.text for p in packed]
    assert texts == ["Must keep", "Solid neighbour"]


def test_pack_grounding_always_keeps_evidence_even_below_min_score():
    chunks = [
        _scored("Thin evidence", score=0.05, from_evidence=True),
        _scored("Noise", score=0.1),
    ]
    packed = pack_grounding(chunks, min_score=0.3)
    assert len(packed) == 1
    assert packed[0].from_evidence is True


def test_format_grounding_uses_settings_defaults_when_kwargs_omitted(monkeypatch):
    from app import retrieval

    monkeypatch.setattr(
        retrieval.settings,
        "grounding_max_chars",
        300,
        raising=False,
    )
    monkeypatch.setattr(
        retrieval.settings,
        "grounding_max_chars_per_chunk",
        80,
        raising=False,
    )
    rendered = format_grounding([_scored("X" * 500), _scored("Y" * 500)])
    assert len(rendered) <= 300


# ------------------------------------------------------------------- call sites


def test_build_user_prompt_puts_the_task_after_a_short_context():
    """Weaker models follow the final instruction more reliably than a buried one."""
    from app.generate.prompts import build_user_prompt

    prompt = build_user_prompt(
        concept_name="Entropy",
        concept_summary="Uncertainty measure",
        context="[1] Info theory\nEntropy is expected surprise.",
        count=2,
    )
    assert prompt.index("CONTEXT:") < prompt.index("Write 2 item")
    assert prompt.rstrip().endswith("Write 2 item(s) about Entropy.")


def test_judge_grounding_respects_the_shared_compact_budget(monkeypatch):
    from app.grading import pipeline as grading_pipeline
    from app.retrieval import format_grounding as real_format

    calls: list[dict] = []

    def spy(chunks, **kwargs):
        calls.append(kwargs)
        return real_format(chunks, **kwargs) if chunks else ""

    monkeypatch.setattr(grading_pipeline, "format_grounding", spy)

    chunk = _chunk("Judge me " * 200)
    item = SimpleNamespace(grounding_chunk_ids=[chunk.id])
    db = SimpleNamespace(
        execute=lambda _stmt: SimpleNamespace(
            scalars=lambda: iter([chunk]),
        )
    )

    # Import after monkeypatch target exists; call the private helper.
    text = grading_pipeline._grounding_text(db, item)
    assert calls, "judge must route through format_grounding"
    # No hard-coded 6000 override that blows past free-model budgets.
    max_chars = calls[0].get("max_chars")
    assert max_chars is None or max_chars <= 4000
    assert isinstance(text, str)
