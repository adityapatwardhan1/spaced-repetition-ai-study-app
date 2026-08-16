"""Deterministic matching, including when it must defer to the judge."""

import pytest

from app.grading.matcher import match_answer, normalize, similarity, singularize, strip_filler


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Gradient Descent  ", "gradient descent"),
        ("the loss function", "loss function"),
        ("Naïve Bayes", "naive bayes"),
        ("O(n log n)!", "o n log n"),
        ("two", "2"),
        ("Twelve", "12"),
        ("90%", "90%"),
        ("C++", "c++"),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_normalize_handles_none_and_empty():
    assert normalize("") == ""
    assert normalize(None) == ""  # type: ignore[arg-type]


def test_singularize_common_plurals():
    assert singularize("vectors") == "vector"
    assert singularize("classes") == "class"
    assert singularize("entropies") == "entropy"
    assert singularize("loss") == "loss"


def test_singularize_is_a_stemmer_not_a_dictionary():
    """Irregular plurals only need to fold consistently, not correctly."""
    assert singularize("matrices") == singularize("matrices")
    assert singularize("matrices") != singularize("matrix")


def test_strip_filler_removes_connectives():
    assert strip_filler("the rate of change is") == "the rate change"


# ------------------------------------------------------------------- exact path


def test_exact_match_is_case_and_space_insensitive():
    matched, grader, score = match_answer("  Gradient DESCENT ", ["gradient descent"])
    assert (matched, grader, score) == (True, "exact", 1.0)


def test_article_and_plural_differences_still_match_exactly():
    for response in ("the support vectors", "Support Vector", "support vectors"):
        matched, grader, _ = match_answer(response, ["support vector"])
        assert (matched, grader) == (True, "exact"), response


def test_number_words_match_digits():
    matched, grader, _ = match_answer("two", ["2"])
    assert (matched, grader) == (True, "exact")


def test_any_accepted_variant_matches():
    matched, _, _ = match_answer("SVM", ["support vector machine", "svm"])
    assert matched


# ------------------------------------------------------------------- fuzzy path


def test_typo_is_accepted_as_fuzzy():
    matched, grader, _ = match_answer("gradient decent", ["gradient descent"])
    assert (matched, grader) == (True, "fuzzy")


def test_clearly_unrelated_answer_is_marked_wrong_without_the_judge():
    matched, grader, _ = match_answer("photosynthesis", ["gradient descent"])
    assert (matched, grader) == (False, "fuzzy")


def test_blank_answer_is_wrong_without_the_judge():
    matched, grader, score = match_answer("   ", ["anything"])
    assert (matched, grader, score) == (False, "exact", 0.0)


# --------------------------------------------------------------- judge handoff


def test_near_miss_escalates_to_the_judge():
    """A plausible near-miss is often an unanticipated synonym, not an error."""
    matched, grader, score = match_answer("steepest descent method", ["gradient descent"])
    assert matched is False
    assert grader is None
    assert 0.0 < score < 1.0


def test_shared_key_term_escalates_even_when_dissimilar():
    matched, grader, _ = match_answer(
        "an approach based on regularization of the weights", ["regularization"]
    )
    assert grader is None


def test_no_accepted_answers_escalates():
    matched, grader, _ = match_answer("anything", [])
    assert (matched, grader) == (False, None)


def test_threshold_is_configurable():
    lenient = match_answer("gradient descnt", ["gradient descent"], threshold=0.5)
    strict = match_answer("gradient descnt", ["gradient descent"], threshold=0.999)
    assert lenient[0] is True
    assert strict[0] is False


def test_similarity_is_symmetric_and_bounded():
    assert similarity("abc", "abc") == 1.0
    assert similarity("abc", "xyz") == pytest.approx(similarity("xyz", "abc"))
    assert 0.0 <= similarity("gradient", "gradients") <= 1.0
