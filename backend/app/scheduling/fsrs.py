"""FSRS 6 wrapper.

ConceptState stores a flattened FSRS Card. This module is the only place that
knows how to convert between the two, so the rest of the app never touches the
library's types directly.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from fsrs import Card, Rating, ReviewLog, Scheduler, State

from app.config import settings
from app.models import ConceptState

# Stability (in days) at which the stability component of mastery saturates.
MASTERY_STABILITY_TARGET_DAYS = 180
# Concepts still being learned cannot claim high mastery no matter the accuracy.
LEARNING_MASTERY_CAP = 4
# Recent-accuracy window used in the mastery blend.
RECENT_WINDOW = 5
# An "Easy" rating additionally requires answering this fast.
EASY_MAX_LATENCY_MS = 20_000


@lru_cache(maxsize=1)
def get_scheduler() -> Scheduler:
    return Scheduler(
        desired_retention=settings.fsrs_desired_retention,
        maximum_interval=settings.fsrs_maximum_interval,
        enable_fuzzing=True,
    )


def new_state_fields() -> dict:
    """Column values for a brand-new concept, taken from a fresh FSRS card."""
    card = Card()
    return {
        "mastery_level": 1,
        "due_at": card.due,
        "stability": card.stability,
        "difficulty": card.difficulty,
        "fsrs_state": int(card.state),
        "fsrs_step": card.step,
        "reps": 0,
        "lapses": 0,
        "last_review": None,
        "last_tested_at": None,
        "total_attempts": 0,
        "correct_attempts": 0,
        "recent_accuracy": 0.0,
    }


def to_card(state: ConceptState) -> Card:
    return Card(
        state=State(state.fsrs_state),
        step=state.fsrs_step,
        stability=state.stability,
        difficulty=state.difficulty,
        due=_as_utc(state.due_at),
        last_review=_as_utc(state.last_review),
    )


def apply_card(state: ConceptState, card: Card) -> None:
    state.due_at = card.due
    state.stability = card.stability
    state.difficulty = card.difficulty
    state.fsrs_state = int(card.state)
    state.fsrs_step = card.step
    state.last_review = card.last_review


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    # FSRS rejects naive datetimes; Postgres hands them back tz-aware, but a
    # freshly constructed object in tests may not be.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def score_to_rating(score: float, latency_ms: int | None = None) -> Rating:
    """Map a 0-1 grade onto an FSRS rating.

    Easy additionally requires speed: recalling something correctly but slowly is
    a Good, not an Easy, and treating it as Easy inflates the interval.
    """
    if score < 0.5:
        return Rating.Again
    if score < 0.75:
        return Rating.Hard
    if score < 0.95:
        return Rating.Good
    if latency_ms is not None and latency_ms > EASY_MAX_LATENCY_MS:
        return Rating.Good
    return Rating.Easy


def retrievability(state: ConceptState, at: datetime | None = None) -> float:
    """Probability of recall right now. Never-reviewed concepts return 0."""
    if state.last_review is None or state.stability is None:
        return 0.0
    return float(get_scheduler().get_card_retrievability(to_card(state), at or datetime.now(UTC)))


def compute_mastery(state: ConceptState) -> int:
    """Derive the 1-10 score shown to the user.

    Stability answers "how long will this stick", recent accuracy answers "is it
    working right now". Blending both keeps a long interval from masking a run
    of recent failures.
    """
    stability_days = state.stability or 0.0
    stability_component = min(
        1.0, math.log1p(max(0.0, stability_days)) / math.log1p(MASTERY_STABILITY_TARGET_DAYS)
    )
    raw = 0.7 * stability_component + 0.3 * max(0.0, min(1.0, state.recent_accuracy))
    mastery = round(1 + 9 * raw)

    if state.fsrs_state in (int(State.Learning), int(State.Relearning)):
        mastery = min(mastery, LEARNING_MASTERY_CAP)
    if state.reps == 0:
        return 1
    return max(1, min(10, int(mastery)))


@dataclass
class ReviewOutcome:
    rating: Rating
    previous_mastery: int
    mastery: int
    due_at: datetime
    interval_days: float
    review_datetime: datetime


def review(
    state: ConceptState,
    score: float,
    *,
    latency_ms: int | None = None,
    rating: Rating | None = None,
    at: datetime | None = None,
) -> tuple[ReviewOutcome, ReviewLog]:
    """Apply one graded answer to a concept's schedule and mastery."""
    scheduler = get_scheduler()
    now = at or datetime.now(UTC)
    rating = rating or score_to_rating(score, latency_ms)
    previous_mastery = state.mastery_level

    card, log = scheduler.review_card(
        to_card(state),
        rating,
        review_datetime=now,
        review_duration=latency_ms,
    )
    apply_card(state, card)

    state.reps += 1
    if rating == Rating.Again:
        state.lapses += 1
    state.total_attempts += 1
    if score >= 0.75:
        state.correct_attempts += 1
    state.last_tested_at = now
    state.recent_accuracy = _blend_accuracy(state.recent_accuracy, score, state.total_attempts)
    state.mastery_level = compute_mastery(state)

    interval_days = max(0.0, (state.due_at - now).total_seconds() / 86400)
    outcome = ReviewOutcome(
        rating=rating,
        previous_mastery=previous_mastery,
        mastery=state.mastery_level,
        due_at=state.due_at,
        interval_days=interval_days,
        review_datetime=now,
    )
    return outcome, log


def _blend_accuracy(current: float, score: float, total_attempts: int) -> float:
    """Exponential moving average approximating the last RECENT_WINDOW attempts.

    Storing a true window would mean querying attempt history on every review;
    an EMA with the equivalent decay is one float and behaves the same way.
    """
    if total_attempts <= 1:
        return max(0.0, min(1.0, score))
    alpha = 2.0 / (RECENT_WINDOW + 1)
    return max(0.0, min(1.0, current + alpha * (score - current)))


def replay(state: ConceptState, logs: list[ReviewLog]) -> None:
    """Recompute a schedule from stored history.

    Used when a grade is overridden or FSRS parameters change. Cards here are
    rebuilt from ConceptState on demand and carry a throwaway card_id, so the
    history has to be re-pointed at the card being replayed or the library
    rejects it.
    """
    card = to_card(state)
    adopted = [
        ReviewLog(
            card_id=card.card_id,
            rating=log.rating,
            review_datetime=_as_utc(log.review_datetime),
            review_duration=log.review_duration,
        )
        for log in logs
    ]
    card = get_scheduler().reschedule_card(card, adopted)
    apply_card(state, card)
    state.mastery_level = compute_mastery(state)


def to_review_log(concept_id, log: ReviewLog):
    from app.models import ReviewLogEntry

    data = log.to_dict()
    return ReviewLogEntry(
        concept_id=concept_id,
        rating=int(data["rating"]),
        review_datetime=datetime.fromisoformat(data["review_datetime"]),
        review_duration=data.get("review_duration"),
    )


def from_review_log_rows(rows) -> list[ReviewLog]:
    return [
        ReviewLog.from_dict(
            {
                "card_id": 0,
                "rating": row.rating,
                "review_datetime": _as_utc(row.review_datetime).isoformat(),
                "review_duration": row.review_duration,
            }
        )
        for row in rows
    ]


def forecast(state: ConceptState, days: int = 30) -> list[tuple[datetime, float]]:
    """Projected retrievability curve, used by the stats view."""
    scheduler = get_scheduler()
    card = to_card(state)
    if card.last_review is None:
        return []
    start = datetime.now(UTC)
    points = []
    for day in range(days + 1):
        at = start + timedelta(days=day)
        points.append((at, float(scheduler.get_card_retrievability(card, at))))
    return points
