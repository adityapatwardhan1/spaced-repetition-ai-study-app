"""Grading dispatch: what gets decided locally and what reaches the judge."""

import pytest

from app.grading import pipeline
from app.grading.judge import Judgement
from app.llm import LLMError
from app.models import Grader, Item, ItemKind


def make_item(kind: ItemKind, payload: dict, answer: dict) -> Item:
    return Item(
        kind=str(kind),
        payload=payload,
        answer=answer,
        difficulty=3,
        grounding_chunk_ids=[],
    )


@pytest.fixture
def spy_judge(monkeypatch):
    """Replaces the LLM judge with a recorder, so we can assert it was skipped."""
    calls: list[dict] = []

    def fake_judge(**kwargs):
        calls.append(kwargs)
        return Judgement(
            score=0.9,
            verdict="correct",
            rationale="Covers the key idea.",
            missing_points=[],
        )

    monkeypatch.setattr(pipeline, "judge_answer", fake_judge)
    return calls


# ------------------------------------------------------------------- flashcards


@pytest.mark.parametrize(
    ("rating", "score", "correct"),
    [(1, 0.0, False), (2, 0.6, False), (3, 0.85, True), (4, 1.0, True)],
)
def test_flashcard_self_rating_maps_to_score(rating, score, correct):
    item = make_item(ItemKind.flashcard, {"front": "Entropy?"}, {"back": "Uncertainty."})
    result = pipeline.grade(None, item, self_rating=rating)
    assert (result.score, result.is_correct) == (score, correct)
    assert result.grader == Grader.self_rated
    assert result.correct_answer == "Uncertainty."


def test_flashcard_without_a_rating_counts_as_a_miss():
    item = make_item(ItemKind.flashcard, {"front": "Entropy?"}, {"back": "Uncertainty."})
    assert pipeline.grade(None, item).score == 0.0


# -------------------------------------------------------------- multiple choice


def test_mcq_correct_choice():
    item = make_item(
        ItemKind.mcq,
        {"question": "Which minimizes loss?", "options": ["a", "b", "c", "d"]},
        {"correct_index": 2, "explanation": "Because c."},
    )
    result = pipeline.grade(None, item, selected_index=2)
    assert (result.score, result.is_correct, result.grader) == (1.0, True, Grader.exact)
    assert result.explanation == "Because c."


def test_mcq_wrong_choice_returns_the_right_index():
    item = make_item(
        ItemKind.mcq,
        {"question": "q", "options": ["a", "b", "c", "d"]},
        {"correct_index": 2},
    )
    result = pipeline.grade(None, item, selected_index=0)
    assert result.is_correct is False
    assert result.correct_answer == 2


def test_mcq_with_no_selection_is_wrong():
    item = make_item(ItemKind.mcq, {"question": "q", "options": []}, {"correct_index": 0})
    assert pipeline.grade(None, item, selected_index=None).is_correct is False


# ---------------------------------------------------------------------- match


def test_match_pair_compares_the_paired_definition():
    item = make_item(
        ItemKind.match_pair, {"term": "Entropy"}, {"definition": "A measure of uncertainty"}
    )
    assert pipeline.grade(None, item, response_text="A measure of uncertainty").is_correct
    assert not pipeline.grade(None, item, response_text="A measure of error").is_correct


# ------------------------------------------------------------- fill in the blank


def test_fill_blank_exact_answer_never_calls_the_judge(spy_judge):
    item = make_item(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls step size."},
        {"answer": "learning rate", "accepted_answers": ["learning rate", "step size"]},
    )
    result = pipeline.grade(None, item, response_text="Learning Rate")
    assert (result.score, result.grader) == (1.0, Grader.exact)
    assert spy_judge == [], "an exact match must not cost an LLM call"


def test_fill_blank_typo_is_graded_as_fuzzy_without_the_judge(spy_judge):
    item = make_item(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls step size."},
        {"answer": "learning rate", "accepted_answers": []},
    )
    result = pipeline.grade(None, item, response_text="learnign rate")
    assert result.is_correct is True
    assert result.grader == Grader.fuzzy
    assert spy_judge == []


def test_fill_blank_clearly_wrong_answer_skips_the_judge(spy_judge):
    item = make_item(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls step size."},
        {"answer": "learning rate", "accepted_answers": []},
    )
    result = pipeline.grade(None, item, response_text="photosynthesis")
    assert result.is_correct is False
    assert spy_judge == []


def test_fill_blank_near_miss_escalates_to_the_judge(spy_judge):
    item = make_item(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls step size."},
        {"answer": "learning rate", "accepted_answers": []},
    )
    result = pipeline.grade(None, item, response_text="learning speed")
    assert len(spy_judge) == 1
    assert spy_judge[0]["model_answer"] == "learning rate"
    assert result.grader == Grader.llm
    assert result.is_correct is True


def test_fill_blank_falls_back_when_the_judge_is_unavailable(monkeypatch):
    def broken_judge(**_):
        raise LLMError("no api key")

    monkeypatch.setattr(pipeline, "judge_answer", broken_judge)
    item = make_item(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls step size."},
        {"answer": "learning rate", "accepted_answers": []},
    )
    result = pipeline.grade(None, item, response_text="learning speed")
    assert result.is_correct is False
    assert result.grader == Grader.fuzzy
    assert "exact matching" in result.rationale


def test_fill_blank_accepts_the_canonical_answer_even_if_not_listed(spy_judge):
    item = make_item(
        ItemKind.fill_blank,
        {"prompt": "The _____ controls step size."},
        {"answer": "learning rate", "accepted_answers": ["lr"]},
    )
    assert pipeline.grade(None, item, response_text="learning rate").is_correct


# ------------------------------------------------------------------- conceptual


def test_conceptual_answers_always_go_to_the_judge(spy_judge):
    item = make_item(
        ItemKind.conceptual,
        {"question": "Why does regularization help?"},
        {"key_points": ["penalizes complexity", "reduces variance"], "model_answer": "..."},
    )
    result = pipeline.grade(None, item, response_text="It keeps the weights small.")
    assert len(spy_judge) == 1
    assert spy_judge[0]["key_points"] == ["penalizes complexity", "reduces variance"]
    assert result.grader == Grader.llm
    assert result.rationale == "Covers the key idea."


def test_blank_conceptual_answer_short_circuits_the_judge(spy_judge):
    item = make_item(
        ItemKind.conceptual,
        {"question": "Why does regularization help?"},
        {"key_points": ["penalizes complexity"], "model_answer": "..."},
    )
    result = pipeline.grade(None, item, response_text="   ")
    assert spy_judge == []
    assert result.score == 0.0
    assert result.missing_points == ["penalizes complexity"]


def test_judgement_below_threshold_is_incorrect(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "judge_answer",
        lambda **_: Judgement(
            score=0.5,
            verdict="partial",
            rationale="Half of it.",
            missing_points=["reduces variance"],
            incorrect_claims=["it removes bias"],
        ),
    )
    item = make_item(
        ItemKind.conceptual,
        {"question": "q"},
        {"key_points": ["a", "b"], "model_answer": "m"},
    )
    result = pipeline.grade(None, item, response_text="partly right")
    assert result.score == 0.5
    assert result.is_correct is False
    assert result.missing_points == ["reduces variance"]
    assert result.incorrect_claims == ["it removes bias"]


def test_partial_credit_at_the_threshold_counts_as_correct(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "judge_answer",
        lambda **_: Judgement(score=pipeline.CORRECT_THRESHOLD, verdict="partial", rationale=""),
    )
    item = make_item(ItemKind.conceptual, {"question": "q"}, {"key_points": ["a"]})
    assert pipeline.grade(None, item, response_text="close enough").is_correct is True


def test_unknown_item_kind_is_rejected():
    item = make_item(ItemKind.conceptual, {}, {})
    item.kind = "sudoku"
    with pytest.raises(ValueError):
        pipeline.grade(None, item, response_text="x")
