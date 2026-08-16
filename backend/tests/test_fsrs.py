"""FSRS mapping, mastery, and interval monotonicity."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fsrs import Rating, State

from app.models import ConceptState
from app.scheduling.fsrs import (
    EASY_MAX_LATENCY_MS,
    LEARNING_MASTERY_CAP,
    compute_mastery,
    forecast,
    from_review_log_rows,
    new_state_fields,
    replay,
    retrievability,
    review,
    score_to_rating,
    to_card,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def fresh_state(**overrides) -> ConceptState:
    fields = new_state_fields()
    fields.update(overrides)
    return ConceptState(**fields)


def graduated_state(**overrides) -> ConceptState:
    """A concept past the learning steps, which is where intervals get interesting."""
    state = fresh_state()
    state.fsrs_state = int(State.Review)
    state.stability = 10.0
    state.difficulty = 5.0
    state.reps = 3
    state.last_review = NOW - timedelta(days=10)
    state.due_at = NOW
    state.recent_accuracy = 0.8
    state.total_attempts = 3
    state.correct_attempts = 3
    for key, value in overrides.items():
        setattr(state, key, value)
    return state


# --------------------------------------------------------------- rating mapping


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (0.0, Rating.Again),
        (0.49, Rating.Again),
        (0.5, Rating.Hard),
        (0.74, Rating.Hard),
        (0.75, Rating.Good),
        (0.94, Rating.Good),
        (0.95, Rating.Easy),
        (1.0, Rating.Easy),
    ],
)
def test_score_to_rating_boundaries(score, expected):
    assert score_to_rating(score) == expected


def test_rating_is_monotonic_in_score():
    ratings = [int(score_to_rating(s / 100)) for s in range(0, 101)]
    assert ratings == sorted(ratings)


def test_slow_perfect_answer_is_good_not_easy():
    assert score_to_rating(1.0, latency_ms=EASY_MAX_LATENCY_MS + 1) == Rating.Good
    assert score_to_rating(1.0, latency_ms=EASY_MAX_LATENCY_MS - 1) == Rating.Easy


# ------------------------------------------------------------------- intervals


def test_interval_is_monotonic_in_rating(no_fuzz_scheduler):
    """Better ratings must never schedule a review sooner than worse ones."""
    intervals = []
    for score in (0.0, 0.6, 0.8, 1.0):
        outcome, _ = review(graduated_state(), score, at=NOW, latency_ms=1000)
        intervals.append(outcome.interval_days)
    assert intervals == sorted(intervals)
    assert intervals[0] < intervals[-1]


def test_repeated_success_stretches_the_interval(no_fuzz_scheduler):
    """This is what makes well-known concepts stop showing up."""
    state = graduated_state()
    at = NOW
    intervals = []
    for _ in range(6):
        outcome, _ = review(state, 1.0, at=at, latency_ms=1000)
        intervals.append(outcome.interval_days)
        at = outcome.due_at
    assert intervals == sorted(intervals)
    assert intervals[-1] > intervals[0] * 2


def test_interval_grows_with_stability(no_fuzz_scheduler):
    intervals = []
    for stability in (1.0, 5.0, 20.0, 90.0):
        outcome, _ = review(graduated_state(stability=stability), 0.8, at=NOW, latency_ms=1000)
        intervals.append(outcome.interval_days)
    assert intervals == sorted(intervals)


def test_failure_shortens_the_interval(no_fuzz_scheduler):
    state = graduated_state(stability=60.0)
    outcome, _ = review(state, 0.0, at=NOW)
    assert outcome.rating == Rating.Again
    assert outcome.interval_days < 1
    assert state.lapses == 1


def test_interval_respects_the_configured_maximum(no_fuzz_scheduler):
    from app.config import settings

    state = graduated_state(stability=100_000.0)
    outcome, _ = review(state, 1.0, at=NOW, latency_ms=500)
    assert outcome.interval_days <= settings.fsrs_maximum_interval + 1


# --------------------------------------------------------------------- mastery


def test_new_concept_starts_at_mastery_one():
    assert compute_mastery(fresh_state()) == 1


def test_mastery_is_monotonic_in_stability():
    levels = [
        compute_mastery(
            fresh_state(
                stability=stability,
                reps=5,
                recent_accuracy=0.9,
                fsrs_state=int(State.Review),
            )
        )
        for stability in (0.5, 2, 7, 30, 120, 365)
    ]
    assert levels == sorted(levels)
    assert levels[0] < levels[-1]


def test_mastery_is_monotonic_in_recent_accuracy():
    levels = [
        compute_mastery(
            fresh_state(
                stability=30.0,
                reps=5,
                recent_accuracy=accuracy,
                fsrs_state=int(State.Review),
            )
        )
        for accuracy in (0.0, 0.25, 0.5, 0.75, 1.0)
    ]
    assert levels == sorted(levels)


def test_mastery_stays_in_range():
    for stability in (0.0, 1.0, 1_000_000.0):
        for accuracy in (0.0, 0.5, 1.0):
            level = compute_mastery(
                fresh_state(
                    stability=stability,
                    reps=9,
                    recent_accuracy=accuracy,
                    fsrs_state=int(State.Review),
                )
            )
            assert 1 <= level <= 10


def test_learning_concepts_are_capped():
    """A long interval on a card still in learning does not mean it is known."""
    state = fresh_state(
        stability=200.0, reps=2, recent_accuracy=1.0, fsrs_state=int(State.Learning)
    )
    assert compute_mastery(state) == LEARNING_MASTERY_CAP

    state.fsrs_state = int(State.Relearning)
    assert compute_mastery(state) == LEARNING_MASTERY_CAP

    state.fsrs_state = int(State.Review)
    assert compute_mastery(state) > LEARNING_MASTERY_CAP


def test_long_interval_cannot_hide_recent_failures(no_fuzz_scheduler):
    state = graduated_state(stability=120.0, recent_accuracy=1.0, reps=10, total_attempts=10)
    before = compute_mastery(state)
    at = NOW
    for _ in range(3):
        outcome, _ = review(state, 0.0, at=at)
        at = at + timedelta(minutes=10)
    assert outcome.mastery < before


def test_mastery_climbs_over_a_run_of_correct_answers(no_fuzz_scheduler):
    state = fresh_state()
    at = NOW
    levels = []
    for _ in range(8):
        outcome, _ = review(state, 1.0, at=at, latency_ms=1500)
        levels.append(outcome.mastery)
        at = outcome.due_at
    assert levels[-1] > levels[0]
    assert levels == sorted(levels)


# ------------------------------------------------------------- review plumbing


def test_review_updates_counters_and_reports_the_delta(no_fuzz_scheduler):
    state = graduated_state()
    state.mastery_level = compute_mastery(state)
    before = state.mastery_level

    outcome, log = review(state, 1.0, at=NOW, latency_ms=1200)

    assert outcome.previous_mastery == before
    assert outcome.mastery == state.mastery_level
    assert outcome.review_datetime == NOW
    assert state.reps == 4
    assert state.total_attempts == 4
    assert state.correct_attempts == 4
    assert state.last_tested_at == NOW
    assert log is not None


def test_partial_credit_does_not_count_as_correct(no_fuzz_scheduler):
    state = graduated_state()
    review(state, 0.6, at=NOW)
    assert state.total_attempts == 4
    assert state.correct_attempts == 3


def test_recent_accuracy_tracks_the_latest_answers(no_fuzz_scheduler):
    state = fresh_state()
    at = NOW
    for _ in range(5):
        outcome, _ = review(state, 1.0, at=at, latency_ms=1000)
        at = outcome.due_at
    high = state.recent_accuracy
    for _ in range(5):
        outcome, _ = review(state, 0.0, at=at)
        at = at + timedelta(minutes=5)
    assert state.recent_accuracy < high
    assert 0.0 <= state.recent_accuracy <= 1.0


def test_explicit_rating_overrides_the_score_mapping(no_fuzz_scheduler):
    state = graduated_state()
    outcome, _ = review(state, 0.1, rating=Rating.Easy, at=NOW)
    assert outcome.rating == Rating.Easy
    assert outcome.interval_days > 1


# --------------------------------------------------------------- retrievability


def test_retrievability_is_zero_before_the_first_review():
    assert retrievability(fresh_state(), NOW) == 0.0


def test_retrievability_decays_with_time():
    state = graduated_state()
    values = [retrievability(state, NOW + timedelta(days=d)) for d in (0, 5, 15, 60)]
    assert values == sorted(values, reverse=True)
    assert all(0.0 <= v <= 1.0 for v in values)


def test_naive_datetimes_are_accepted():
    """Rows built in memory may be naive; FSRS rejects naive datetimes."""
    state = graduated_state()
    state.last_review = state.last_review.replace(tzinfo=None)
    state.due_at = state.due_at.replace(tzinfo=None)
    card = to_card(state)
    assert card.due.tzinfo is not None
    assert card.last_review.tzinfo is not None


def test_replay_rebuilds_the_schedule_from_stored_history(no_fuzz_scheduler):
    """The grade-override path replays logs read back out of the database."""
    state = graduated_state()
    at = NOW
    rows = []
    for score in (1.0, 0.0, 1.0):
        outcome, log = review(state, score, at=at, latency_ms=1000)
        rows.append(
            SimpleNamespace(
                rating=int(log.rating),
                review_datetime=log.review_datetime,
                review_duration=log.review_duration,
            )
        )
        at = max(outcome.due_at, at + timedelta(minutes=10))

    logs = from_review_log_rows(rows)
    # Rows carry no card id, which is exactly the case FSRS rejects if unhandled.
    assert all(log.card_id == 0 for log in logs)

    replay(state, logs)
    assert state.stability > 0
    assert state.due_at is not None
    assert 1 <= state.mastery_level <= 10


def test_replay_of_all_correct_history_beats_a_lapsed_one(no_fuzz_scheduler):
    def history(scores) -> list:
        state = graduated_state()
        at = NOW
        rows = []
        for score in scores:
            outcome, log = review(state, score, at=at, latency_ms=1000)
            rows.append(
                SimpleNamespace(
                    rating=int(log.rating),
                    review_datetime=log.review_datetime,
                    review_duration=log.review_duration,
                )
            )
            at = max(outcome.due_at, at + timedelta(minutes=10))
        return rows

    perfect, lapsed = graduated_state(), graduated_state()
    replay(perfect, from_review_log_rows(history([1.0, 1.0, 1.0])))
    replay(lapsed, from_review_log_rows(history([1.0, 0.0, 1.0])))
    assert perfect.stability > lapsed.stability


def test_naive_stored_timestamps_replay_without_error(no_fuzz_scheduler):
    state = graduated_state()
    _, log = review(state, 1.0, at=NOW, latency_ms=1000)
    rows = [
        SimpleNamespace(
            rating=int(log.rating),
            review_datetime=log.review_datetime.replace(tzinfo=None),
            review_duration=None,
        )
    ]
    replay(state, from_review_log_rows(rows))
    assert state.due_at is not None


def test_forecast_is_empty_for_never_reviewed_concepts():
    assert forecast(fresh_state()) == []


def test_forecast_returns_one_point_per_day():
    points = forecast(graduated_state(), days=10)
    assert len(points) == 11
    assert [p[1] for p in points] == sorted([p[1] for p in points], reverse=True)
