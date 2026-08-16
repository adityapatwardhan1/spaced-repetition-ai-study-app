"""Concept name folding and clustering.

Dedupe is what keeps "SVM" from the lecture notes and "Support Vector Machine"
from the textbook on one schedule instead of two.
"""

import math

import pytest

from app.concepts import pipeline
from app.concepts.pipeline import (
    Candidate,
    Cluster,
    _add_to_cluster,
    _cluster,
    _cosine,
    normalize_name,
)
from app.config import settings

CHUNK_ID = "11111111-1111-1111-1111-111111111111"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Support Vector Machine", "support vector machine"),
        ("SVMs", "svm"),
        ("The Bias-Variance Tradeoff", "bias-variance tradeoff"),
        # Accents fold and whitespace collapses; the crude plural strip is
        # harmless as long as every name goes through it.
        ("  Naïve   Bayes ", "naive baye"),
        ("k-Nearest Neighbours!", "k-nearest neighbour"),
        ("C++", "c++"),
        ("F#", "f#"),
        ("Loss", "loss"),
        ("Bias", "bia"),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


def test_normalize_name_folds_plurals_and_articles():
    assert normalize_name("The Eigenvectors") == normalize_name("eigenvector")


def test_normalize_name_keeps_short_words_intact():
    """Stripping the 's' from a three-letter name would mangle it."""
    assert normalize_name("Its") == "its"


def unit(*values: float) -> list[float]:
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def make_candidate(name: str, embedding: list[float], salience: float = 0.5) -> Candidate:
    return Candidate(
        name=name,
        kind="term",
        summary=f"About {name}.",
        salience=salience,
        chunk_id=CHUNK_ID,
        embedding=embedding,
    )


@pytest.fixture
def no_existing_concepts(monkeypatch):
    """Cluster against an empty study set, so no database is needed."""
    monkeypatch.setattr(pipeline, "_find_existing", lambda *a, **k: None)


def test_cosine_similarity_bounds():
    assert _cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert _cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert _cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_identical_names_collapse_regardless_of_embedding(no_existing_concepts):
    clusters = _cluster(
        [
            make_candidate("Gradient Descent", unit(1, 0, 0)),
            make_candidate("gradient descent", unit(0, 1, 0)),
        ],
        db=None,
        study_set_id=None,
    )
    assert len(clusters) == 1
    assert len(clusters[0].members) == 2


def test_similar_embeddings_collapse(no_existing_concepts):
    close = unit(1.0, 0.02, 0.0)
    clusters = _cluster(
        [
            make_candidate("Support Vector Machine", unit(1, 0, 0), salience=0.9),
            make_candidate("SVM", close, salience=0.4),
        ],
        db=None,
        study_set_id=None,
    )
    assert len(clusters) == 1
    names = {m.name for m in clusters[0].members}
    assert names == {"Support Vector Machine", "SVM"}


def test_distinct_concepts_stay_separate(no_existing_concepts):
    clusters = _cluster(
        [
            make_candidate("Gradient Descent", unit(1, 0, 0)),
            make_candidate("Bayes Rule", unit(0, 1, 0)),
            make_candidate("Eigenvector", unit(0, 0, 1)),
        ],
        db=None,
        study_set_id=None,
    )
    assert len(clusters) == 3


def test_similarity_just_below_the_threshold_does_not_merge(no_existing_concepts):
    # Build a vector whose cosine against (1,0) is just under the threshold.
    target = settings.concept_merge_similarity - 0.05
    angle = math.acos(target)
    clusters = _cluster(
        [
            make_candidate("A", unit(1, 0)),
            make_candidate("B", unit(math.cos(angle), math.sin(angle))),
        ],
        db=None,
        study_set_id=None,
    )
    assert len(clusters) == 2


def test_most_salient_candidate_anchors_the_cluster(no_existing_concepts):
    clusters = _cluster(
        [
            make_candidate("Minor Mention", unit(1, 0.01), salience=0.2),
            make_candidate("Central Idea", unit(1, 0), salience=0.95),
        ],
        db=None,
        study_set_id=None,
    )
    assert len(clusters) == 1
    assert clusters[0].members[0].name == "Central Idea"
    assert clusters[0].best_salience == 0.95


def test_centroid_is_the_running_mean_of_members():
    cluster = Cluster(members=[make_candidate("A", [1.0, 0.0])], centroid=[1.0, 0.0])
    _add_to_cluster(cluster, make_candidate("B", [0.0, 1.0]))
    assert cluster.centroid == pytest.approx([0.5, 0.5])
    _add_to_cluster(cluster, make_candidate("C", [0.0, 1.0]))
    assert cluster.centroid == pytest.approx([1 / 3, 2 / 3])


def test_candidates_without_embeddings_still_cluster_by_name(no_existing_concepts):
    clusters = _cluster(
        [
            Candidate("Entropy", "term", "s", 0.5, CHUNK_ID),
            Candidate("entropy", "term", "s", 0.5, CHUNK_ID),
            Candidate("Cross Entropy", "term", "s", 0.5, CHUNK_ID),
        ],
        db=None,
        study_set_id=None,
    )
    assert sorted(len(c.members) for c in clusters) == [1, 2]


def test_empty_candidate_list_yields_no_clusters(no_existing_concepts):
    assert _cluster([], db=None, study_set_id=None) == []
