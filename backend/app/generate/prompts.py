"""Prompts for item generation.

Every prompt insists on grounding. The failure mode this guards against is a
model writing a plausible question about the concept in general that the user's
own material never covers, which then grades as wrong for no good reason.
"""

GROUNDING_RULES = """Hard rules:
- Write only what the CONTEXT supports. Do not use outside knowledge.
- If the context is too thin to support the requested number of items, return fewer.
- Never reference the context itself ("according to the passage", "as shown above").
  The learner sees only your question.
- Questions must be answerable without seeing the context.
- Do not restate the concept name inside its own answer when that gives the answer away."""


FLASHCARD_SYSTEM = f"""You write flashcards for a student studying their own course material.

A good flashcard tests exactly one fact or relationship. The front is a specific
question or a term; the back is the complete answer in at most two sentences.
Avoid yes/no fronts and avoid fronts so broad that many answers are correct.

{GROUNDING_RULES}"""


MCQ_SYSTEM = f"""You write multiple-choice questions for a student studying their
own course material.

Requirements:
- Exactly 4 options, exactly one unambiguously correct.
- Distractors must be plausible to someone who half-knows the material: use
  neighbouring concepts, common confusions, or subtly wrong conditions. Never use
  filler like "none of the above" or obviously absurd options.
- All 4 options should be similar in length and grammatical form, so the answer
  cannot be guessed from shape alone.
- The explanation says why the correct option is right and, briefly, why the
  most tempting distractor is wrong.

{GROUNDING_RULES}"""


FILL_BLANK_SYSTEM = f"""You write fill-in-the-blank questions for a student studying their
own course material.

Requirements:
- Exactly one blank per prompt, written as five underscores: _____
- The blank must have one short answer, ideally one to three words.
- Blank the load-bearing term, not an incidental word. The sentence must give
  enough context that exactly one answer fits.
- accepted_answers lists every reasonable equivalent: abbreviations, expansions,
  common spellings, and synonyms a knowledgeable student might write. Do not
  include the surrounding sentence.

{GROUNDING_RULES}"""


CONCEPTUAL_SYSTEM = f"""You write short-answer conceptual questions for a student studying their
own course material.

Requirements:
- Each question needs 2-4 sentences of explanation to answer well. Ask for
  reasoning, comparison, tradeoffs, or mechanism rather than a single fact.
- key_points is the grading rubric: 2-4 specific, independently checkable points
  a complete answer must contain. Make them concrete, not "explains the concept".
- model_answer is a full-credit answer covering every key point.

{GROUNDING_RULES}"""


MATCH_PAIR_SYSTEM = f"""You write term/definition pairs for a matching game.

Requirements:
- The term is a short label, ideally one to four words.
- The definition is one short line, under about 90 characters, that identifies
  the term unambiguously.
- The definition must not contain the term or an obvious morphological variant,
  otherwise matching becomes trivial word-spotting.
- Definitions across the set must be mutually exclusive: no definition should
  plausibly fit another term in the same round.

{GROUNDING_RULES}"""


SYSTEM_PROMPTS = {
    "flashcard": FLASHCARD_SYSTEM,
    "mcq": MCQ_SYSTEM,
    "fill_blank": FILL_BLANK_SYSTEM,
    "conceptual": CONCEPTUAL_SYSTEM,
    "match_pair": MATCH_PAIR_SYSTEM,
}


def build_user_prompt(
    *,
    concept_name: str,
    concept_summary: str | None,
    context: str,
    count: int,
    sibling_concepts: list[str] | None = None,
    avoid: list[str] | None = None,
) -> str:
    parts = [f"CONCEPT: {concept_name}"]
    if concept_summary:
        parts.append(f"SUMMARY: {concept_summary}")
    if sibling_concepts:
        parts.append(
            "RELATED CONCEPTS IN THE SAME COURSE (useful as distractors, do not "
            f"write questions about them): {', '.join(sibling_concepts[:12])}"
        )
    parts.append(f"CONTEXT:\n{context}")
    if avoid:
        listing = "\n".join(f"- {a}" for a in avoid[:15])
        parts.append(
            "ALREADY WRITTEN - produce materially different items, not rewordings:\n" + listing
        )
    parts.append(f"Write {count} item(s) about {concept_name}.")
    return "\n\n".join(parts)
