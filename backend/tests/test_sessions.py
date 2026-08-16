"""End-to-end session flow, one test per mode.

These use a pre-filled item bank so no generation happens, and stub the judge so
conceptual answers stay offline. What is under test is the wiring: plan building,
grading, FSRS updates, learn-mode repetition, and grade overrides.
"""

import math
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import sessions as session_module
from app.config import settings
from app.grading import pipeline as grading_pipeline
from app.grading.judge import Judgement
from app.models import (
    Attempt,
    Concept,
    ConceptState,
    Grader,
    Item,
    ItemKind,
    ReviewLogEntry,
    SessionMode,
    StudySet,
)
from app.scheduling.fsrs import new_state_fields
from app.sessions import (
    SessionError,
    create_session,
    current_item,
    override_attempt,
    record_attempt,
    requeue_item,
    should_repeat,
)

DIM = settings.embedding_dimensions


def database_available() -> bool:
    try:
        from app.db import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM items LIMIT 1"))
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not database_available(),
    reason="Postgres with the migrations applied is not reachable",
)


def vector(seed: int) -> list[float]:
    values = [math.sin(seed + i) for i in range(4)] + [0.0] * (DIM - 4)
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


@pytest.fixture
def db():
    from app.db import SessionLocal, engine

    connection = engine.connect()
    transaction = connection.begin()
    session = SessionLocal(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def stub_judge(monkeypatch):
    """Grades conceptual answers by length, deterministically and for free."""

    def fake_judge(*, student_answer: str, key_points: list[str], **_):
        score = 1.0 if len(student_answer.split()) >= 5 else 0.2
        return Judgement(
            score=score,
            verdict="correct" if score > 0.8 else "incorrect",
            rationale="Stubbed judgement.",
            missing_points=[] if score > 0.8 else list(key_points),
        )

    monkeypatch.setattr(grading_pipeline, "judge_answer", fake_judge)


@pytest.fixture
def no_generation(monkeypatch):
    """Fail loudly if a session tries to call the model for more items."""

    def forbidden(*_args, **_kwargs):
        raise AssertionError("the item bank should have covered this session")

    monkeypatch.setattr(session_module, "ensure_items", _bank_only(forbidden))


def _bank_only(on_shortfall):
    from app.generate.pipeline import _available_items

    def ensure_items(db, concept, kind, *, needed, include_notes=True, progress=None):
        available = _available_items(db, concept.id, kind)
        if len(available) < needed:
            on_shortfall()
        return available

    return ensure_items


@pytest.fixture
def study_set(db) -> StudySet:
    study_set = StudySet(name="Session Set")
    db.add(study_set)
    db.flush()
    return study_set


def add_concept(db, study_set, name: str, *, salience: float = 0.8, seed: int = 1) -> Concept:
    concept = Concept(
        study_set_id=study_set.id,
        name=name,
        normalized_name=name.lower(),
        aliases=[],
        summary=f"About {name}.",
        kind="term",
        salience=salience,
        embedding=vector(seed),
    )
    db.add(concept)
    db.flush()
    db.add(
        ConceptState(
            concept_id=concept.id, study_set_id=study_set.id, **new_state_fields()
        )
    )
    db.flush()
    return concept


def add_item(db, concept: Concept, kind: ItemKind, index: int) -> Item:
    payloads = {
        ItemKind.flashcard: (
            {"front": f"Define {concept.name} #{index}", "hint": None},
            {"back": f"{concept.name} means this."},
        ),
        ItemKind.mcq: (
            {
                "question": f"Which describes {concept.name}? #{index}",
                "options": ["right", "wrong a", "wrong b", "wrong c"],
            },
            {"correct_index": 0, "correct_option": "right", "explanation": "Because."},
        ),
        ItemKind.fill_blank: (
            {"prompt": f"The _____ is central to {concept.name}. #{index}"},
            {"answer": "margin", "accepted_answers": ["margin"]},
        ),
        ItemKind.conceptual: (
            {"question": f"Explain {concept.name} in your own words. #{index}"},
            {
                "key_points": [f"{concept.name} definition", "why it matters"],
                "model_answer": "A full answer.",
            },
        ),
        ItemKind.match_pair: (
            {"term": f"{concept.name} #{index}"},
            {"definition": f"The defining property number {index}."},
        ),
    }
    payload, answer = payloads[kind]
    item = Item(
        study_set_id=concept.study_set_id,
        concept_id=concept.id,
        kind=str(kind),
        payload=payload,
        answer=answer,
        difficulty=3,
        grounding_chunk_ids=[],
        content_hash=uuid4().hex,
    )
    db.add(item)
    db.flush()
    return item


@pytest.fixture
def stocked_set(db, study_set):
    """Three concepts with a full item bank for every kind."""
    concepts = [
        add_concept(db, study_set, name, salience=0.9 - i * 0.1, seed=i + 1)
        for i, name in enumerate(["Margin", "Kernel Trick", "Soft Margin"])
    ]
    for concept in concepts:
        for kind in ItemKind:
            for index in range(4):
                add_item(db, concept, kind, index)
    return study_set, concepts


# ------------------------------------------------------------------- building


def test_flashcard_session_only_draws_flashcards(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=6)
    assert len(built.items) == 6
    assert {i.kind for i in built.items} == {str(ItemKind.flashcard)}
    assert built.session.cursor == 0
    assert built.session.item_ids == [i.id for i in built.items]


def test_quiz_session_mixes_question_kinds(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.quiz, size=9)
    kinds = {i.kind for i in built.items}
    assert kinds <= {str(ItemKind.mcq), str(ItemKind.fill_blank), str(ItemKind.conceptual)}
    assert len(kinds) >= 2, "a quiz should not be all one kind"
    assert len(built.items) == 9


def test_quiz_composition_can_be_requested(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(
        db,
        study_set.id,
        mode=SessionMode.quiz,
        size=6,
        composition={"mcq": 6, "fill_blank": 0, "conceptual": 0},
    )
    assert {i.kind for i in built.items} == {str(ItemKind.mcq)}


def test_match_session_is_clamped_to_a_playable_board(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.match, size=99)
    assert 6 <= len(built.items) <= 10
    assert {i.kind for i in built.items} == {str(ItemKind.match_pair)}


def test_learn_session_covers_one_item_per_concept(db, stocked_set, no_generation):
    study_set, concepts = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.learn, size=10)
    assert len(built.items) == len(concepts)
    assert len({i.concept_id for i in built.items}) == len(concepts)


def test_session_spreads_across_concepts(db, stocked_set, no_generation):
    study_set, concepts = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=9)
    per_concept = {c.id: 0 for c in concepts}
    for item in built.items:
        per_concept[item.concept_id] += 1
    assert all(count <= session_module.MAX_PER_CONCEPT for count in per_concept.values())
    assert all(count > 0 for count in per_concept.values())


def test_session_can_be_limited_to_chosen_concepts(db, stocked_set, no_generation):
    study_set, concepts = stocked_set
    target = concepts[1]
    built = create_session(
        db,
        study_set.id,
        mode=SessionMode.flashcards,
        size=3,
        concept_ids=[target.id],
    )
    assert {i.concept_id for i in built.items} == {target.id}


def test_showing_items_records_rotation_state(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=3)
    for item in built.items:
        assert item.times_shown == 1
        assert item.last_shown_at is not None

    # A second session prefers items that have not been shown yet.
    again = create_session(db, study_set.id, mode=SessionMode.flashcards, size=3)
    assert not ({i.id for i in built.items} & {i.id for i in again.items})


def test_empty_study_set_cannot_start_a_session(db, study_set):
    with pytest.raises(SessionError, match="no concepts"):
        create_session(db, study_set.id, mode=SessionMode.quiz)


# -------------------------------------------------------------------- answering


def test_mcq_answer_updates_schedule_and_mastery(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=3, composition={"mcq": 3}
    )
    item = current_item(db, built.session)
    state = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one()
    assert state.reps == 0

    attempt, result, outcome = record_attempt(
        db, built.session, item, selected_index=0, latency_ms=2500
    )

    assert result.is_correct is True
    assert attempt.grader == str(Grader.exact)
    assert attempt.fsrs_rating == int(outcome.rating)
    assert built.session.cursor == 1

    refreshed = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one()
    assert refreshed.reps == 1
    assert refreshed.last_tested_at is not None
    assert refreshed.due_at > state.due_at
    assert refreshed.mastery_level >= 1

    logs = db.query(ReviewLogEntry).filter(ReviewLogEntry.concept_id == item.concept_id).all()
    assert len(logs) == 1


def test_wrong_answer_lowers_the_schedule(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=2, composition={"mcq": 2}
    )
    item = current_item(db, built.session)
    _, result, outcome = record_attempt(db, built.session, item, selected_index=1)
    assert result.is_correct is False
    assert outcome.interval_days < 1


def test_flashcard_self_rating_drives_the_schedule(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=2)
    item = current_item(db, built.session)
    attempt, result, outcome = record_attempt(db, built.session, item, self_rating=4)
    assert result.grader == Grader.self_rated
    assert attempt.fsrs_rating == 4
    assert outcome.interval_days > 0


def test_conceptual_answer_is_graded_by_the_judge(db, stocked_set, no_generation, stub_judge):
    study_set, _ = stocked_set
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=2, composition={"conceptual": 2}
    )
    item = current_item(db, built.session)
    attempt, result, _ = record_attempt(
        db,
        built.session,
        item,
        response_text="It is the distance to the nearest training points, maximized.",
    )
    assert result.grader == Grader.llm
    assert attempt.judge_rationale == "Stubbed judgement."
    assert result.is_correct is True


def test_walking_a_whole_session_ends_cleanly(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=5)
    for _ in range(5):
        item = current_item(db, built.session)
        assert item is not None
        record_attempt(db, built.session, item, self_rating=3)
    assert current_item(db, built.session) is None
    assert built.session.cursor == 5
    assert db.query(Attempt).filter(Attempt.session_id == built.session.id).count() == 5


# ------------------------------------------------------------------ learn mode


def test_learn_mode_repeats_until_two_good_answers(db, stocked_set, no_generation, stub_judge):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.learn, size=3)
    item = current_item(db, built.session)

    attempt, _, _ = record_attempt(db, built.session, item, response_text="no idea")
    assert should_repeat(db, built.session, attempt) is True

    good = "The margin is the distance from the boundary to the closest points."
    attempt, _, _ = record_attempt(db, built.session, item, response_text=good)
    assert should_repeat(db, built.session, attempt) is True, "one good answer is not enough"

    attempt, _, _ = record_attempt(db, built.session, item, response_text=good)
    assert should_repeat(db, built.session, attempt) is False


def test_other_modes_never_repeat(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.quiz, size=2)
    item = current_item(db, built.session)
    attempt, _, _ = record_attempt(db, built.session, item, selected_index=3)
    assert should_repeat(db, built.session, attempt) is False


def test_requeued_item_comes_back_a_few_slots_later(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=6)
    first = built.session.item_ids[0]
    built.session.cursor = 1

    requeue_item(built.session, first)
    assert built.session.item_ids[3] == first
    assert len(built.session.item_ids) == 7


def test_requeue_at_the_end_appends(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(db, study_set.id, mode=SessionMode.flashcards, size=3)
    built.session.cursor = 3
    requeue_item(built.session, built.session.item_ids[0])
    assert len(built.session.item_ids) == 4


# -------------------------------------------------------------------- override


def test_override_flips_the_grade_and_replays_the_schedule(
    db, stocked_set, no_generation, stub_judge
):
    study_set, _ = stocked_set
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=2, composition={"conceptual": 2}
    )
    item = current_item(db, built.session)
    attempt, _, _ = record_attempt(db, built.session, item, response_text="too short")
    assert attempt.is_correct is False

    state_before = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one()

    corrected = override_attempt(db, attempt, is_correct=True)

    assert corrected.is_correct is True
    assert corrected.score == 1.0
    assert corrected.grader == "override"
    assert corrected.was_overridden is True

    state_after = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one()
    assert state_after.correct_attempts == state_before.correct_attempts + 1
    assert state_after.recent_accuracy > state_before.recent_accuracy
    assert state_after.due_at > state_before.due_at


def test_override_to_incorrect_walks_the_schedule_back(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=2, composition={"mcq": 2}
    )
    item = current_item(db, built.session)
    attempt, _, _ = record_attempt(db, built.session, item, selected_index=0)
    due_before = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one().due_at

    override_attempt(db, attempt, is_correct=False)

    due_after = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one().due_at
    assert due_after < due_before


def test_repeated_overrides_do_not_double_count(db, stocked_set, no_generation):
    study_set, _ = stocked_set
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=2, composition={"mcq": 2}
    )
    item = current_item(db, built.session)
    attempt, _, _ = record_attempt(db, built.session, item, selected_index=1)

    override_attempt(db, attempt, is_correct=True)
    once = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one().correct_attempts

    override_attempt(db, attempt, is_correct=True)
    twice = db.execute(
        ConceptState.__table__.select().where(ConceptState.concept_id == item.concept_id)
    ).one().correct_attempts

    assert once == twice
    assert twice <= 1
