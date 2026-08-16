"""Item-bank selection modes for flashcards and quizzes.

Flashcards reuse the bank unless the user explicitly asks to regenerate.
Quizzes expose bank / mixed / fresh: draw existing items, split half-and-half,
or generate everything new (appending to the study-set bank either way).
"""

from uuid import UUID

import pytest

from app.models.enums import BankMode, ItemKind, SessionMode
from app.sessions import bank_plan


# ------------------------------------------------------------------- pure plan


@pytest.mark.parametrize(
    "mode,wanted,bank_size,from_bank,to_generate",
    [
        (BankMode.bank, 10, 20, 10, 0),
        (BankMode.bank, 10, 4, 4, 0),  # never invent cards silently
        (BankMode.mixed, 10, 20, 5, 5),
        (BankMode.mixed, 9, 20, 4, 5),  # odd sizes: bank gets the floor
        (BankMode.mixed, 10, 2, 2, 8),  # bank short → generate the rest
        (BankMode.fresh, 10, 20, 0, 10),
        (BankMode.fresh, 7, 0, 0, 7),
    ],
)
def test_bank_plan_counts(mode, wanted, bank_size, from_bank, to_generate):
    plan = bank_plan(mode, wanted=wanted, bank_available=bank_size)
    assert plan.from_bank == from_bank
    assert plan.to_generate == to_generate


def test_flashcards_default_bank_mode_is_reuse_only():
    from app.schemas.session import SessionCreate

    body = SessionCreate(mode=SessionMode.flashcards)
    assert body.bank_mode == BankMode.bank
    assert body.regenerate is False


def test_quiz_default_bank_mode_is_bank():
    from app.schemas.session import SessionCreate

    body = SessionCreate(mode=SessionMode.quiz)
    assert body.bank_mode == BankMode.bank


def test_regenerate_forces_fresh_generation_for_flashcards():
    from app.schemas.session import SessionCreate

    body = SessionCreate(mode=SessionMode.flashcards, regenerate=True)
    assert body.effective_bank_mode() == BankMode.fresh


# ------------------------------------------------------------------- sessions


def database_available() -> bool:
    try:
        from sqlalchemy import text

        from app.db import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM items LIMIT 1"))
        return True
    except Exception:
        return False


pytestmark_db = pytest.mark.skipif(
    not database_available(),
    reason="Postgres with the migrations applied is not reachable",
)


@pytest.fixture
def db():
    from sqlalchemy import text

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
def stocked(db):
    """Two concepts with a healthy quiz + flashcard bank, no LLM needed."""
    import math

    from app.config import settings
    from app.models import Concept, ConceptState, Item, ItemKind, StudySet
    from app.scheduling.fsrs import new_state_fields

    dim = settings.embedding_dimensions

    def vector(seed: int) -> list[float]:
        values = [math.sin(seed + i) for i in range(4)] + [0.0] * (dim - 4)
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        return [v / norm for v in values]

    study_set = StudySet(name="Bank modes")
    db.add(study_set)
    db.flush()

    concepts = []
    for i, name in enumerate(["Alpha", "Beta"], start=1):
        concept = Concept(
            study_set_id=study_set.id,
            name=name,
            normalized_name=name.lower(),
            summary=f"About {name}",
            kind="term",
            salience=0.8,
            embedding=vector(i),
            is_active=True,
        )
        db.add(concept)
        db.flush()
        db.add(
            ConceptState(
                concept_id=concept.id,
                study_set_id=study_set.id,
                **new_state_fields(),
            )
        )
        concepts.append(concept)

        for n in range(6):
            db.add(
                Item(
                    study_set_id=study_set.id,
                    concept_id=concept.id,
                    kind=str(ItemKind.flashcard),
                    payload={"front": f"{name} flash {n}?"},
                    answer={"back": f"answer {n}"},
                    difficulty=2,
                    grounding_chunk_ids=[],
                    content_hash=f"flash-{concept.id}-{n}",
                    embedding=vector(i * 10 + n),
                )
            )
            db.add(
                Item(
                    study_set_id=study_set.id,
                    concept_id=concept.id,
                    kind=str(ItemKind.mcq),
                    payload={
                        "question": f"{name} mcq {n}?",
                        "options": ["a", "b", "c", "d"],
                    },
                    answer={"index": 0},
                    difficulty=2,
                    grounding_chunk_ids=[],
                    content_hash=f"mcq-{concept.id}-{n}",
                    embedding=vector(i * 20 + n),
                )
            )
            db.add(
                Item(
                    study_set_id=study_set.id,
                    concept_id=concept.id,
                    kind=str(ItemKind.fill_blank),
                    payload={"prompt": f"{name} is _____."},
                    answer={"accepted": [name.lower()]},
                    difficulty=2,
                    grounding_chunk_ids=[],
                    content_hash=f"blank-{concept.id}-{n}",
                    embedding=vector(i * 30 + n),
                )
            )
            db.add(
                Item(
                    study_set_id=study_set.id,
                    concept_id=concept.id,
                    kind=str(ItemKind.conceptual),
                    payload={"question": f"Explain {name} {n}."},
                    answer={"key_points": ["one", "two"], "model_answer": "x"},
                    difficulty=3,
                    grounding_chunk_ids=[],
                    content_hash=f"concept-{concept.id}-{n}",
                    embedding=vector(i * 40 + n),
                )
            )
    db.flush()
    return study_set, concepts


@pytestmark_db
def test_flashcard_session_never_calls_generate_by_default(db, stocked, monkeypatch):
    from app.sessions import create_session

    study_set, _ = stocked

    def boom(*_a, **_k):
        raise AssertionError("flashcards must not regenerate unless asked")

    monkeypatch.setattr("app.sessions.generate_items", boom)

    built = create_session(
        db, study_set.id, mode=SessionMode.flashcards, size=6, bank_mode=BankMode.bank
    )
    assert len(built.items) == 6
    assert all(i.kind == str(ItemKind.flashcard) for i in built.items)


@pytestmark_db
def test_flashcard_session_errors_when_bank_empty_without_regenerate(db, monkeypatch):
    from app.models import Concept, ConceptState, StudySet
    from app.scheduling.fsrs import new_state_fields
    from app.sessions import SessionError, create_session

    study_set = StudySet(name="Empty flash bank")
    db.add(study_set)
    db.flush()
    concept = Concept(
        study_set_id=study_set.id,
        name="Lonely",
        normalized_name="lonely",
        kind="term",
        salience=1.0,
        is_active=True,
    )
    db.add(concept)
    db.flush()
    db.add(
        ConceptState(
            concept_id=concept.id,
            study_set_id=study_set.id,
            **new_state_fields(),
        )
    )
    db.flush()

    with pytest.raises(SessionError, match="flashcard|bank|regenerate"):
        create_session(
            db,
            study_set.id,
            mode=SessionMode.flashcards,
            size=5,
            bank_mode=BankMode.bank,
        )


@pytestmark_db
def test_flashcard_regenerate_appends_new_cards(db, stocked, monkeypatch):
    from app.models import Item
    from app.sessions import create_session

    study_set, concepts = stocked
    before = db.query(Item).filter(Item.kind == str(ItemKind.flashcard)).count()

    created_ids: list[UUID] = []

    def fake_generate(db, concept, kind, *, count=4, include_notes=True, progress=None):
        assert kind == ItemKind.flashcard
        items = []
        for i in range(count):
            item = Item(
                study_set_id=concept.study_set_id,
                concept_id=concept.id,
                kind=str(ItemKind.flashcard),
                payload={"front": f"New {concept.name} {i}?"},
                answer={"back": "fresh"},
                difficulty=2,
                grounding_chunk_ids=[],
                content_hash=f"new-flash-{concept.id}-{i}-{len(created_ids)}",
            )
            db.add(item)
            db.flush()
            created_ids.append(item.id)
            items.append(item)
        return items

    monkeypatch.setattr("app.sessions.generate_items", fake_generate)

    built = create_session(
        db,
        study_set.id,
        mode=SessionMode.flashcards,
        size=4,
        bank_mode=BankMode.fresh,
        regenerate=True,
    )
    assert built.items
    assert any(i.id in created_ids for i in built.items)
    after = db.query(Item).filter(Item.kind == str(ItemKind.flashcard)).count()
    assert after > before


@pytestmark_db
def test_quiz_bank_mode_does_not_generate(db, stocked, monkeypatch):
    from app.sessions import create_session

    study_set, _ = stocked

    def boom(*_a, **_k):
        raise AssertionError("quiz bank mode must not generate")

    monkeypatch.setattr("app.sessions.generate_items", boom)

    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=6, bank_mode=BankMode.bank
    )
    assert len(built.items) == 6
    assert {i.kind for i in built.items} <= {
        str(ItemKind.mcq),
        str(ItemKind.fill_blank),
        str(ItemKind.conceptual),
    }


@pytestmark_db
def test_quiz_mixed_mode_generates_about_half(db, stocked, monkeypatch):
    from app.models import Item
    from app.sessions import create_session

    study_set, _ = stocked
    generated = {"count": 0}

    def fake_generate(db, concept, kind, *, count=4, include_notes=True, progress=None):
        items = []
        for i in range(count):
            item = Item(
                study_set_id=concept.study_set_id,
                concept_id=concept.id,
                kind=str(kind),
                payload={"question": f"mixed {kind} {i}", "options": ["a", "b", "c", "d"]}
                if kind == ItemKind.mcq
                else {"prompt": f"mixed {i} _____"}
                if kind == ItemKind.fill_blank
                else {"question": f"mixed conceptual {i}"},
                answer={"index": 0}
                if kind == ItemKind.mcq
                else {"accepted": ["x"]}
                if kind == ItemKind.fill_blank
                else {"key_points": ["a", "b"], "model_answer": "y"},
                difficulty=2,
                grounding_chunk_ids=[],
                content_hash=f"mixed-{concept.id}-{kind}-{i}-{generated['count']}",
            )
            db.add(item)
            db.flush()
            generated["count"] += 1
            items.append(item)
        return items

    monkeypatch.setattr("app.sessions.generate_items", fake_generate)

    size = 8
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=size, bank_mode=BankMode.mixed
    )
    assert len(built.items) == size
    # Roughly half should be newly generated (append-to-bank).
    assert generated["count"] >= size // 2 - 1
    assert built.session.config.get("bank_mode") == "mixed"


@pytestmark_db
def test_quiz_fresh_mode_generates_all_and_appends(db, stocked, monkeypatch):
    from app.models import Item
    from app.sessions import create_session

    study_set, _ = stocked
    before = (
        db.query(Item)
        .filter(Item.kind.in_([str(ItemKind.mcq), str(ItemKind.fill_blank), str(ItemKind.conceptual)]))
        .count()
    )
    new_ids: list[UUID] = []

    def fake_generate(db, concept, kind, *, count=4, include_notes=True, progress=None):
        items = []
        for i in range(count):
            item = Item(
                study_set_id=concept.study_set_id,
                concept_id=concept.id,
                kind=str(kind),
                payload={"question": f"fresh {kind} {i}", "options": ["a", "b", "c", "d"]}
                if kind == ItemKind.mcq
                else {"prompt": f"fresh {i} _____"}
                if kind == ItemKind.fill_blank
                else {"question": f"fresh conceptual {i}"},
                answer={"index": 0}
                if kind == ItemKind.mcq
                else {"accepted": ["x"]}
                if kind == ItemKind.fill_blank
                else {"key_points": ["a", "b"], "model_answer": "y"},
                difficulty=2,
                grounding_chunk_ids=[],
                content_hash=f"fresh-{concept.id}-{kind}-{i}-{len(new_ids)}",
            )
            db.add(item)
            db.flush()
            new_ids.append(item.id)
            items.append(item)
        return items

    monkeypatch.setattr("app.sessions.generate_items", fake_generate)

    size = 6
    built = create_session(
        db, study_set.id, mode=SessionMode.quiz, size=size, bank_mode=BankMode.fresh
    )
    assert len(built.items) == size
    assert all(i.id in new_ids for i in built.items)
    after = (
        db.query(Item)
        .filter(Item.kind.in_([str(ItemKind.mcq), str(ItemKind.fill_blank), str(ItemKind.conceptual)]))
        .count()
    )
    assert after >= before + size
