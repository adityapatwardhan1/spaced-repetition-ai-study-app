"""Session concept selection and question spreading."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fsrs import State

from app.models import Concept, ConceptState
from app.scheduling.fsrs import new_state_fields
from app.scheduling.selection import select_concepts, spread_questions

NOW = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
SET_ID = uuid4()


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class FakeSession:
    """select_concepts does all its ranking in Python, so the query can be faked."""

    def __init__(self, rows):
        self.rows = rows

    def execute(self, _stmt):
        return FakeResult(self.rows)


def pair(
    name: str,
    *,
    salience: float = 0.5,
    reps: int = 0,
    due_offset_days: float = 0.0,
    stability: float | None = None,
    mastery: int = 1,
) -> tuple[Concept, ConceptState]:
    concept = Concept(
        id=uuid4(),
        study_set_id=SET_ID,
        name=name,
        normalized_name=name.lower(),
        aliases=[],
        summary="",
        kind="term",
        salience=salience,
        is_active=True,
    )
    fields = new_state_fields()
    state = ConceptState(**fields)
    state.concept_id = concept.id
    state.study_set_id = SET_ID
    state.reps = reps
    state.mastery_level = mastery
    state.due_at = NOW + timedelta(days=due_offset_days)
    if reps:
        state.fsrs_state = int(State.Review)
        state.stability = stability if stability is not None else 10.0
        # The last review sits one interval before the due date, so elapsed time
        # and stability together give a realistic retrievability.
        state.last_review = state.due_at - timedelta(days=state.stability)
    return concept, state


def names(selected) -> list[str]:
    return [s.concept.name for s in selected]


def test_due_concepts_come_before_new_ones():
    rows = [
        pair("new-high", salience=0.99),
        pair("due", reps=3, due_offset_days=-2),
    ]
    selected = select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW)
    assert names(selected) == ["due", "new-high"]


def test_new_concepts_come_before_not_yet_due_ones():
    rows = [
        pair("future", reps=5, due_offset_days=30, mastery=2),
        pair("new", salience=0.1),
    ]
    assert names(select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW)) == [
        "new",
        "future",
    ]


def test_most_forgotten_due_concept_comes_first():
    rows = [
        pair("barely-due", reps=3, due_offset_days=-0.1, stability=200.0),
        pair("long-overdue", reps=3, due_offset_days=-60, stability=2.0),
    ]
    assert names(select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW))[0] == "long-overdue"


def test_new_concepts_are_ordered_by_salience():
    rows = [
        pair("minor", salience=0.2),
        pair("central", salience=0.95),
        pair("middling", salience=0.6),
    ]
    assert names(select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW)) == [
        "central",
        "middling",
        "minor",
    ]


def test_remaining_concepts_are_ordered_by_lowest_mastery():
    rows = [
        pair("strong", reps=9, due_offset_days=40, mastery=9),
        pair("weak", reps=9, due_offset_days=40, mastery=2),
        pair("middling", reps=9, due_offset_days=40, mastery=5),
    ]
    assert names(select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW)) == [
        "weak",
        "middling",
        "strong",
    ]


def test_salience_breaks_ties_within_a_group():
    rows = [
        pair("quiet", reps=9, due_offset_days=40, mastery=5, salience=0.2),
        pair("loud", reps=9, due_offset_days=40, mastery=5, salience=0.9),
    ]
    assert names(select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW))[0] == "loud"


def test_limit_truncates_after_ranking():
    rows = [pair(f"c{i}", reps=3, due_offset_days=-i, stability=5.0) for i in range(1, 6)]
    selected = select_concepts(FakeSession(rows), SET_ID, limit=2, at=NOW)
    assert len(selected) == 2
    assert selected[0].reason == "due"


def test_reasons_are_labelled_for_the_ui():
    rows = [
        pair("due", reps=3, due_offset_days=-1),
        pair("new"),
        pair("future", reps=3, due_offset_days=10),
    ]
    selected = select_concepts(FakeSession(rows), SET_ID, limit=10, at=NOW)
    assert [s.reason for s in selected] == ["due", "new", "weakest"]


def test_empty_study_set_selects_nothing():
    assert select_concepts(FakeSession([]), SET_ID, limit=10, at=NOW) == []


# ----------------------------------------------------------------- spreading


def test_questions_are_spread_round_robin():
    selected = select_concepts(
        FakeSession([pair("a"), pair("b"), pair("c")]), SET_ID, limit=3, at=NOW
    )
    allocation = spread_questions(selected, 6)
    assert len(allocation) == 6
    assert [s.concept.name for s in allocation[:3]] == [s.concept.name for s in allocation[3:]]


def test_no_concept_exceeds_the_per_concept_cap():
    selected = select_concepts(FakeSession([pair("a"), pair("b")]), SET_ID, limit=2, at=NOW)
    allocation = spread_questions(selected, 20, max_per_concept=3)
    assert len(allocation) == 6
    for concept_id in {s.concept.id for s in selected}:
        assert sum(1 for s in allocation if s.concept.id == concept_id) == 3


def test_spreading_a_single_concept_respects_the_cap():
    selected = select_concepts(FakeSession([pair("only")]), SET_ID, limit=1, at=NOW)
    assert len(spread_questions(selected, 10, max_per_concept=2)) == 2


def test_spreading_degenerate_inputs():
    selected = select_concepts(FakeSession([pair("a")]), SET_ID, limit=1, at=NOW)
    assert spread_questions([], 5) == []
    assert spread_questions(selected, 0) == []


def test_spreading_preserves_priority_order():
    """The first pass must follow the ranking, so a short quiz covers what is due."""
    rows = [
        pair("due", reps=3, due_offset_days=-5, stability=1.0),
        pair("new", salience=0.9),
    ]
    selected = select_concepts(FakeSession(rows), SET_ID, limit=2, at=NOW)
    allocation = spread_questions(selected, 2)
    assert [s.concept.name for s in allocation] == ["due", "new"]
