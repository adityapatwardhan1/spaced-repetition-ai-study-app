"""Item normalization, blank handling, and hash dedupe.

Generated items are only as good as the validation in front of them: a malformed
MCQ or a fill-in-the-blank with no blank would reach the user as a broken card.
"""

from uuid import uuid4

import pytest

from app.generate.pipeline import BLANK, _ensure_single_blank, _normalize, content_hash
from app.models import ItemKind

SET_ID = uuid4()


# ------------------------------------------------------------------ flashcards


def test_flashcard_normalizes_and_trims():
    item = _normalize(
        ItemKind.flashcard, {"front": "  What is entropy? ", "back": " Uncertainty. "}
    )
    assert item is not None
    assert item.payload == {"front": "What is entropy?", "hint": None}
    assert item.answer == {"back": "Uncertainty."}
    assert item.dedupe_text == "What is entropy?"


def test_flashcard_keeps_a_hint():
    item = _normalize(ItemKind.flashcard, {"front": "f", "back": "b", "hint": "starts with U"})
    assert item.payload["hint"] == "starts with U"


@pytest.mark.parametrize("raw", [{"front": "", "back": "b"}, {"front": "f", "back": "  "}, {}])
def test_flashcard_missing_a_side_is_dropped(raw):
    assert _normalize(ItemKind.flashcard, raw) is None


# --------------------------------------------------------------- multiple choice


def valid_mcq(**overrides) -> dict:
    raw = {
        "question": "Which method minimizes a loss function?",
        "options": ["Gradient descent", "Bayes rule", "PCA", "K-means"],
        "correct_index": 0,
        "explanation": "It follows the negative gradient.",
        "difficulty": 2,
    }
    raw.update(overrides)
    return raw


def test_mcq_carries_the_resolved_answer():
    item = _normalize(ItemKind.mcq, valid_mcq())
    assert item.answer["correct_index"] == 0
    assert item.answer["correct_option"] == "Gradient descent"
    assert item.difficulty == 2


@pytest.mark.parametrize(
    "overrides",
    [
        {"options": ["a", "b", "c"]},  # too few
        {"options": ["a", "b", "c", "d", "e"]},  # too many
        {"correct_index": 9},  # out of range
        {"correct_index": None},
        {"correct_index": "0"},  # not an int
        {"question": ""},
        {"options": ["Same", "same", "c", "d"]},  # duplicate options
    ],
)
def test_malformed_mcq_is_dropped(overrides):
    assert _normalize(ItemKind.mcq, valid_mcq(**overrides)) is None


def test_difficulty_is_clamped_to_the_allowed_range():
    assert _normalize(ItemKind.mcq, valid_mcq(difficulty=99)).difficulty == 5
    assert _normalize(ItemKind.mcq, valid_mcq(difficulty=-3)).difficulty == 1
    assert _normalize(ItemKind.mcq, valid_mcq(difficulty=None)).difficulty == 3


# ------------------------------------------------------------- fill in the blank


def test_fill_blank_keeps_a_canonical_single_blank():
    item = _normalize(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls the step size.", "answer": "learning rate"},
    )
    assert item.payload["prompt"].count(BLANK) == 1
    assert item.answer["accepted_answers"] == ["learning rate"]


def test_fill_blank_accepted_answers_include_the_canonical_one():
    item = _normalize(
        ItemKind.fill_blank,
        {
            "prompt": "The _____ controls the step size.",
            "answer": "learning rate",
            "accepted_answers": ["step size", "learning rate"],
        },
    )
    assert item.answer["accepted_answers"] == ["learning rate", "step size"]


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("The ___ controls it.", f"The {BLANK} controls it."),
        ("The __________ controls it.", f"The {BLANK} controls it."),
        ("The [blank] controls it.", f"The {BLANK} controls it."),
        ("The [ BLANK ] controls it.", f"The {BLANK} controls it."),
    ],
)
def test_blank_markers_are_normalized(prompt, expected):
    assert _ensure_single_blank(prompt, "answer") == expected


def test_prompt_without_a_blank_gets_one_where_the_answer_appears():
    result = _ensure_single_blank("The learning rate controls the step size.", "learning rate")
    assert result == f"The {BLANK} controls the step size."


def test_prompt_with_neither_a_blank_nor_the_answer_is_rejected():
    assert _ensure_single_blank("Something unrelated entirely.", "learning rate") is None


def test_prompt_with_multiple_blanks_is_rejected():
    assert _ensure_single_blank("The ___ controls the ___ size.", "learning rate") is None


def test_fill_blank_missing_an_answer_is_dropped():
    assert _normalize(ItemKind.fill_blank, {"prompt": "The _____ works.", "answer": ""}) is None


# ------------------------------------------------------------------- conceptual


def test_conceptual_requires_at_least_two_key_points():
    raw = {
        "question": "Why does regularization reduce overfitting?",
        "key_points": ["penalizes complexity", "trades bias for variance"],
        "model_answer": "It constrains the hypothesis space.",
    }
    item = _normalize(ItemKind.conceptual, raw)
    assert item.answer["key_points"] == raw["key_points"]

    assert _normalize(ItemKind.conceptual, {**raw, "key_points": ["only one"]}) is None


def test_conceptual_key_points_are_capped():
    item = _normalize(
        ItemKind.conceptual,
        {"question": "q", "key_points": [f"point {i}" for i in range(9)]},
    )
    assert len(item.answer["key_points"]) == 4


# ------------------------------------------------------------------ match pairs


def test_match_pair_is_kept_when_the_definition_stands_alone():
    item = _normalize(
        ItemKind.match_pair,
        {"term": "Entropy", "definition": "A measure of uncertainty in a distribution"},
    )
    assert item.payload == {"term": "Entropy"}
    assert item.dedupe_text.startswith("Entropy|")


def test_match_pair_giving_away_its_own_term_is_dropped():
    assert (
        _normalize(
            ItemKind.match_pair,
            {"term": "Entropy", "definition": "The entropy of a distribution"},
        )
        is None
    )


# ---------------------------------------------------------------- content hash


def test_content_hash_ignores_case_and_whitespace():
    a = content_hash(SET_ID, "mcq", "  What   is Entropy? ")
    b = content_hash(SET_ID, "mcq", "what is entropy?")
    assert a == b


def test_content_hash_separates_kinds_and_study_sets():
    base = content_hash(SET_ID, "mcq", "same text")
    assert base != content_hash(SET_ID, "flashcard", "same text")
    assert base != content_hash(uuid4(), "mcq", "same text")


def test_content_hash_is_stable_across_calls():
    assert content_hash(SET_ID, "mcq", "text") == content_hash(SET_ID, "mcq", "text")


def test_unknown_kind_normalizes_to_nothing():
    assert _normalize("sudoku", {"front": "f", "back": "b"}) is None
