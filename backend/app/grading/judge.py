"""LLM-as-a-judge for conceptual and unresolved short answers."""

import logging
from dataclasses import dataclass, field

from app.config import settings
from app.llm import LLMError, get_client
from app.llm.schemas import JUDGE_SCHEMA

log = logging.getLogger(__name__)

JUDGE_SYSTEM = """You grade a student's answer against a rubric.

Grade ONLY against the RUBRIC and the SOURCE MATERIAL provided. This is the
student's own course material and it is the authority here. If their answer
matches the source but contradicts what you believe to be true, it is still
correct. Never penalize an answer for disagreeing with your own knowledge.

Scoring:
- score is the fraction of rubric points the answer covers correctly, 0.0 to 1.0.
- Reward correct substance in any wording. Ignore spelling, grammar, phrasing,
  brevity, and terminology choices that mean the same thing.
- Do not require the student to use the exact words in the rubric.
- Extra correct detail beyond the rubric never lowers the score.
- Deduct only for rubric points that are missing or stated incorrectly.
- An answer that is confidently wrong scores lower than one that is incomplete.

verdict is "correct" at 0.85 or above, "partial" from 0.4 to 0.85, otherwise
"incorrect".

rationale speaks directly to the student in one or two sentences, saying what
they got right and what was missing. Be specific and encouraging, never snide.

missing_points lists rubric points not covered. factually_incorrect_claims lists
statements that contradict the source material; leave it empty if there are none."""


@dataclass
class Judgement:
    score: float
    verdict: str
    rationale: str
    missing_points: list[str] = field(default_factory=list)
    incorrect_claims: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


def judge_answer(
    *,
    question: str,
    student_answer: str,
    key_points: list[str],
    grounding: str = "",
    model_answer: str | None = None,
) -> Judgement:
    if not student_answer.strip():
        return Judgement(
            score=0.0,
            verdict="incorrect",
            rationale="No answer was given.",
            missing_points=list(key_points),
        )

    rubric = "\n".join(f"{i}. {p}" for i, p in enumerate(key_points, start=1)) or "(none given)"
    sections = [
        f"QUESTION:\n{question}",
        f"RUBRIC (key points a full answer must cover):\n{rubric}",
    ]
    if model_answer:
        sections.append(f"REFERENCE ANSWER:\n{model_answer}")
    if grounding:
        sections.append(f"SOURCE MATERIAL:\n{grounding}")
    sections.append(f"STUDENT ANSWER:\n{student_answer}")

    try:
        result = get_client().structured(
            model=settings.openrouter_model_judge,
            system=JUDGE_SYSTEM,
            user="\n\n".join(sections),
            schema=JUDGE_SCHEMA,
            schema_name="answer_judgement",
            temperature=0.0,  # grading must be reproducible
        )
    except LLMError as exc:
        log.error("Judge call failed: %s", exc)
        raise

    data = result.data
    score = max(0.0, min(1.0, float(data.get("score", 0.0))))
    return Judgement(
        score=score,
        verdict=str(data.get("verdict") or _verdict_for(score)),
        rationale=(data.get("rationale") or "").strip(),
        missing_points=[str(p) for p in data.get("missing_points") or []],
        incorrect_claims=[str(p) for p in data.get("factually_incorrect_claims") or []],
        prompt_tokens=result.usage.prompt_tokens,
        completion_tokens=result.usage.completion_tokens,
    )


def _verdict_for(score: float) -> str:
    if score >= 0.85:
        return "correct"
    if score >= 0.4:
        return "partial"
    return "incorrect"
