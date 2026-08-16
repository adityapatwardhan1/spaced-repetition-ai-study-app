"""Concept extraction resilience for free models that ignore JSON schemas."""

from uuid import uuid4

from app.concepts.pipeline import (
    Candidate,
    _candidates_from_payload,
    _candidates_from_markdown_list,
)


def test_candidates_from_payload_accepts_a_wrapped_object():
    chunk_id = uuid4()
    got = _candidates_from_payload(
        {"concepts": [{"name": "Entropy", "kind": "term", "one_line_summary": "Uncertainty", "salience": 0.8}]},
        chunk_id=chunk_id,
        notes_boost=False,
    )
    assert len(got) == 1
    assert got[0].name == "Entropy"
    assert got[0].chunk_id == chunk_id


def test_candidates_from_payload_tolerates_a_bare_list_of_objects():
    got = _candidates_from_payload(
        [{"name": "Bayes theorem", "kind": "theorem", "one_line_summary": "Update beliefs", "salience": 0.9}],
        chunk_id=uuid4(),
        notes_boost=False,
    )
    assert [c.name for c in got] == ["Bayes theorem"]


def test_candidates_from_payload_tolerates_a_bare_list_of_strings():
    got = _candidates_from_payload(
        ["Local realism", "Church-Turing thesis"],
        chunk_id=uuid4(),
        notes_boost=False,
    )
    assert [c.name for c in got] == ["Local realism", "Church-Turing thesis"]
    assert all(isinstance(c, Candidate) for c in got)


def test_candidates_from_payload_accepts_alternate_object_keys():
    got = _candidates_from_payload(
        {
            "concepts": [
                {"concept": "Entropy", "description": "Uncertainty measure"},
                {"title": "Bayes", "summary": "Belief update", "type": "theorem"},
                {"term": "Locality"},
            ]
        },
        chunk_id=uuid4(),
        notes_boost=False,
    )
    assert [c.name for c in got] == ["Entropy", "Bayes", "Locality"]
    assert got[0].summary == "Uncertainty measure"
    assert got[1].kind == "theorem"


def test_candidates_from_payload_skips_junk():
    got = _candidates_from_payload(
        {"concepts": [None, 3, {"name": ""}, {"name": "Ok", "kind": "term"}]},
        chunk_id=uuid4(),
        notes_boost=False,
    )
    assert [c.name for c in got] == ["Ok"]


def test_markdown_bullet_list_recovery():
    text = """
- Probability axiom: sum of probabilities of mutually exhaustive events = 1
- Locality: speed limit of propagation
- Church-Turing thesis: every physical process can be simulated
  not a bullet
* Soft margin: allows misclassified points
"""
    got = _candidates_from_markdown_list(text, chunk_id=uuid4())
    names = [c.name for c in got]
    assert "Probability axiom" in names
    assert "Locality" in names
    assert "Church-Turing thesis" in names
    assert "Soft margin" in names
    assert all(c.summary for c in got)


def test_plain_newline_list_recovery():
    text = (
        "Extended Church-Turing Thesis\n"
        "polynomial blowup\n"
        "local realism\n"
        "this line is way too long to be a concept name because free models sometimes dump prose paragraphs instead of short labels and we should skip those"
    )
    got = _candidates_from_markdown_list(text, chunk_id=uuid4())
    assert [c.name for c in got] == [
        "Extended Church-Turing Thesis",
        "polynomial blowup",
        "local realism",
    ]
