"""Grading dispatch: deterministic where possible, LLM judge where necessary."""

import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.grading.judge import Judgement, judge_answer
from app.grading.matcher import match_answer
from app.llm import LLMError
from app.models import Chunk, Grader, Item, ItemKind
from app.retrieval import ScoredChunk, format_grounding

log = logging.getLogger(__name__)

# A correct-but-fuzzy match is full credit; partial credit only comes from the judge.
CORRECT_THRESHOLD = 0.75


@dataclass
class GradeResult:
    score: float
    is_correct: bool
    grader: Grader
    correct_answer: object = None
    explanation: str | None = None
    rationale: str | None = None
    missing_points: list[str] = field(default_factory=list)
    incorrect_claims: list[str] = field(default_factory=list)


def grade(
    db: Session,
    item: Item,
    *,
    response_text: str | None = None,
    selected_index: int | None = None,
    self_rating: int | None = None,
) -> GradeResult:
    kind = ItemKind(item.kind)
    answer = item.answer or {}

    if kind == ItemKind.flashcard:
        return _grade_flashcard(answer, self_rating)
    if kind == ItemKind.mcq:
        return _grade_mcq(answer, selected_index)
    if kind == ItemKind.match_pair:
        return _grade_match(answer, response_text)
    if kind == ItemKind.fill_blank:
        return _grade_fill_blank(db, item, answer, response_text or "")
    if kind == ItemKind.conceptual:
        return _grade_conceptual(db, item, answer, response_text or "")

    raise ValueError(f"Cannot grade item of kind {item.kind}")


def _grade_flashcard(answer: dict, self_rating: int | None) -> GradeResult:
    """Flashcards are self-rated; the rating maps onto a score for mastery."""
    rating = self_rating or 1
    score = {1: 0.0, 2: 0.6, 3: 0.85, 4: 1.0}.get(rating, 0.0)
    return GradeResult(
        score=score,
        is_correct=score >= CORRECT_THRESHOLD,
        grader=Grader.self_rated,
        correct_answer=answer.get("back"),
    )


def _grade_mcq(answer: dict, selected_index: int | None) -> GradeResult:
    correct_index = answer.get("correct_index")
    is_correct = selected_index is not None and selected_index == correct_index
    return GradeResult(
        score=1.0 if is_correct else 0.0,
        is_correct=is_correct,
        grader=Grader.exact,
        correct_answer=correct_index,
        explanation=answer.get("explanation") or None,
    )


def _grade_match(answer: dict, response_text: str | None) -> GradeResult:
    """The client sends the definition the user paired with this term."""
    expected = (answer.get("definition") or "").strip()
    is_correct = (response_text or "").strip() == expected
    return GradeResult(
        score=1.0 if is_correct else 0.0,
        is_correct=is_correct,
        grader=Grader.exact,
        correct_answer=expected,
    )


def _grade_fill_blank(db: Session, item: Item, answer: dict, response: str) -> GradeResult:
    accepted = list(answer.get("accepted_answers") or [])
    canonical = answer.get("answer") or ""
    if canonical and canonical not in accepted:
        accepted.append(canonical)

    matched, grader_name, _ = match_answer(response, accepted)
    if grader_name is not None:
        return GradeResult(
            score=1.0 if matched else 0.0,
            is_correct=matched,
            grader=Grader.exact if grader_name == "exact" else Grader.fuzzy,
            correct_answer=canonical,
        )

    # Ambiguous: the answer is close enough that it may be an unanticipated synonym.
    try:
        judgement = judge_answer(
            question=(item.payload or {}).get("prompt", ""),
            student_answer=response,
            key_points=[f"The blank is '{canonical}' or an equivalent term."],
            grounding=_grounding_text(db, item),
            model_answer=canonical,
        )
    except LLMError:
        # Fall back to the deterministic verdict rather than failing the answer.
        return GradeResult(
            score=0.0,
            is_correct=False,
            grader=Grader.fuzzy,
            correct_answer=canonical,
            rationale="Automatic grading was unavailable, so this was marked using exact matching.",
        )

    return _from_judgement(judgement, correct_answer=canonical)


def _grade_conceptual(db: Session, item: Item, answer: dict, response: str) -> GradeResult:
    key_points = list(answer.get("key_points") or [])
    model_answer = answer.get("model_answer") or None

    if not response.strip():
        return GradeResult(
            score=0.0,
            is_correct=False,
            grader=Grader.llm,
            correct_answer=model_answer,
            rationale="No answer was given.",
            missing_points=key_points,
        )

    judgement = judge_answer(
        question=(item.payload or {}).get("question", ""),
        student_answer=response,
        key_points=key_points,
        grounding=_grounding_text(db, item),
        model_answer=model_answer,
    )
    return _from_judgement(judgement, correct_answer=model_answer)


def _from_judgement(judgement: Judgement, *, correct_answer) -> GradeResult:
    return GradeResult(
        score=judgement.score,
        is_correct=judgement.score >= CORRECT_THRESHOLD,
        grader=Grader.llm,
        correct_answer=correct_answer,
        rationale=judgement.rationale or None,
        missing_points=judgement.missing_points,
        incorrect_claims=judgement.incorrect_claims,
    )


def _grounding_text(db: Session, item: Item, max_chars: int | None = None) -> str:
    """The source passages this item was written from, so the judge grades
    against the user's material rather than its own priors.

    Uses the same compact formatter as generation so free / weaker models see
    a short, labeled grounding block instead of a 6k dump.
    """
    ids = list(item.grounding_chunk_ids or [])
    if not ids:
        return ""
    chunks = list(db.execute(select(Chunk).where(Chunk.id.in_(ids))).scalars())
    scored = [ScoredChunk(chunk=chunk, score=1.0, from_evidence=True) for chunk in chunks]
    kwargs = {} if max_chars is None else {"max_chars": max_chars}
    return format_grounding(scored, **kwargs)
