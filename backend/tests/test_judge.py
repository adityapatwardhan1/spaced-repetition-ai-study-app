"""LLM-as-a-judge: plumbing (always) and grading accuracy (opt-in).

The regression cases in data/judge_cases.json are the held-out set. They run
against the real model only when RUN_LLM_TESTS=1, since every case costs a call;
everything else here uses a stub so the suite stays offline and free.
"""

import json
import os
from pathlib import Path

import pytest

from app.config import settings
from app.grading import judge as judge_module
from app.grading.judge import JUDGE_SYSTEM, Judgement, _verdict_for, judge_answer
from app.llm import LLMError
from app.llm.client import StructuredResult, Usage

CASES = json.loads((Path(__file__).parent / "data" / "judge_cases.json").read_text())


class StubClient:
    """Captures the request and returns a canned judgement."""

    def __init__(self, payload: dict, usage: Usage | None = None):
        self.payload = payload
        self.usage = usage or Usage(prompt_tokens=120, completion_tokens=40)
        self.calls: list[dict] = []

    def structured(self, **kwargs):
        self.calls.append(kwargs)
        return StructuredResult(data=self.payload, usage=self.usage, model="stub")


@pytest.fixture
def stub_judge(monkeypatch):
    def install(payload: dict) -> StubClient:
        client = StubClient(payload)
        monkeypatch.setattr(judge_module, "get_client", lambda: client)
        return client

    return install


VALID = {
    "score": 0.9,
    "verdict": "correct",
    "rationale": "You covered both points.",
    "missing_points": [],
    "factually_incorrect_claims": [],
}


# ------------------------------------------------------------------- plumbing


def test_empty_answer_never_reaches_the_model(stub_judge):
    client = stub_judge(VALID)
    result = judge_answer(
        question="Why?", student_answer="   ", key_points=["a", "b"]
    )
    assert client.calls == []
    assert result.score == 0.0
    assert result.verdict == "incorrect"
    assert result.missing_points == ["a", "b"]


def test_prompt_carries_rubric_grounding_and_answer(stub_judge):
    client = stub_judge(VALID)
    judge_answer(
        question="What is entropy?",
        student_answer="Expected information.",
        key_points=["expected information content", "maximal when uniform"],
        grounding="Entropy is the expected number of bits.",
        model_answer="The expected information content.",
    )
    user = client.calls[0]["user"]
    assert "What is entropy?" in user
    assert "1. expected information content" in user
    assert "2. maximal when uniform" in user
    assert "Entropy is the expected number of bits." in user
    assert "Expected information." in user
    assert "REFERENCE ANSWER" in user


def test_grading_is_deterministic_and_schema_bound(stub_judge):
    client = stub_judge(VALID)
    judge_answer(question="q", student_answer="a", key_points=["k"])
    call = client.calls[0]
    assert call["temperature"] == 0.0
    assert call["model"] == settings.openrouter_model_judge
    assert call["schema"]["required"]
    assert call["schema"]["additionalProperties"] is False


def test_optional_sections_are_omitted_when_absent(stub_judge):
    client = stub_judge(VALID)
    judge_answer(question="q", student_answer="a", key_points=[])
    user = client.calls[0]["user"]
    assert "REFERENCE ANSWER" not in user
    assert "SOURCE MATERIAL" not in user
    assert "(none given)" in user


def test_usage_is_reported_back_for_accounting(stub_judge):
    stub_judge(VALID)
    result = judge_answer(question="q", student_answer="a", key_points=["k"])
    assert (result.prompt_tokens, result.completion_tokens) == (120, 40)


def test_scores_are_clamped_to_the_unit_interval(stub_judge):
    stub_judge({**VALID, "score": 1.7})
    assert judge_answer(question="q", student_answer="a", key_points=["k"]).score == 1.0

    stub_judge({**VALID, "score": -0.4})
    assert judge_answer(question="q", student_answer="a", key_points=["k"]).score == 0.0


def test_missing_verdict_is_derived_from_the_score(stub_judge):
    stub_judge({"score": 0.5, "rationale": "Half.", "verdict": None})
    assert judge_answer(question="q", student_answer="a", key_points=["k"]).verdict == "partial"


def test_missing_lists_default_to_empty(stub_judge):
    stub_judge({"score": 0.9, "verdict": "correct", "rationale": "ok"})
    result = judge_answer(question="q", student_answer="a", key_points=["k"])
    assert result.missing_points == []
    assert result.incorrect_claims == []


def test_llm_failures_propagate(monkeypatch):
    class Broken:
        def structured(self, **_):
            raise LLMError("upstream 502")

    monkeypatch.setattr(judge_module, "get_client", lambda: Broken())
    with pytest.raises(LLMError):
        judge_answer(question="q", student_answer="a", key_points=["k"])


@pytest.mark.parametrize(
    ("score", "verdict"),
    [(1.0, "correct"), (0.85, "correct"), (0.84, "partial"), (0.4, "partial"), (0.39, "incorrect")],
)
def test_verdict_thresholds(score, verdict):
    assert _verdict_for(score) == verdict


def test_system_prompt_pins_the_source_as_authority():
    """Without this the judge marks the user's own course material wrong."""
    lowered = JUDGE_SYSTEM.lower()
    assert "never penalize an answer for disagreeing with your own knowledge" in lowered
    assert "ignore spelling" in lowered


# ---------------------------------------------------------------- regression set


def test_regression_cases_are_well_formed():
    assert len(CASES) >= 10
    ids = [case["id"] for case in CASES]
    assert len(set(ids)) == len(ids)
    for case in CASES:
        assert case["expected_verdict"] in {"correct", "partial", "incorrect"}
        assert case["key_points"]
        assert case["student_answer"].strip()
    # The set has to contain more than easy wins to be worth anything.
    verdicts = {case["expected_verdict"] for case in CASES}
    assert verdicts == {"correct", "partial", "incorrect"}


def test_regression_cases_are_gradeable_offline(stub_judge):
    """Every case runs end to end through the judge with a stubbed model."""
    for case in CASES:
        stub_judge(
            {
                "score": 0.9,
                "verdict": "correct",
                "rationale": "stub",
                "missing_points": [],
                "factually_incorrect_claims": [],
            }
        )
        result = judge_answer(
            question=case["question"],
            student_answer=case["student_answer"],
            key_points=case["key_points"],
            grounding=case.get("grounding", ""),
        )
        assert isinstance(result, Judgement)


live = pytest.mark.skipif(
    os.environ.get("RUN_LLM_TESTS") != "1" or not settings.openrouter_api_key,
    reason="set RUN_LLM_TESTS=1 with an OPENROUTER_API_KEY to grade against the real model",
)


@live
def test_judge_accuracy_against_held_out_answers():
    """Regression check on judge accuracy. Costs one model call per case."""
    wrong: list[str] = []
    inverted: list[str] = []

    for case in CASES:
        result = judge_answer(
            question=case["question"],
            student_answer=case["student_answer"],
            key_points=case["key_points"],
            grounding=case.get("grounding", ""),
        )
        expected = case["expected_verdict"]
        if result.verdict != expected:
            wrong.append(
                f"{case['id']}: expected {expected}, got {result.verdict} ({result.score})"
            )
        # Calling a correct answer incorrect (or the reverse) is the failure that
        # actually damages a user's schedule.
        if {expected, result.verdict} == {"correct", "incorrect"}:
            inverted.append(case["id"])

    assert not inverted, f"verdict inversions: {inverted}"
    assert len(wrong) <= len(CASES) // 5, "too many mismatches:\n" + "\n".join(wrong)
