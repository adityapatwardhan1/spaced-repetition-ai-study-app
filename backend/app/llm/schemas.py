"""JSON schemas for OpenRouter structured outputs.

Strict mode requires every object to set additionalProperties: false and to list
every property in `required`. Optional fields are expressed as nullable types
rather than omitted keys.
"""

CONCEPT_KINDS = ["term", "technique", "theorem", "process", "other"]


def _obj(properties: dict, *, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else list(properties),
        "additionalProperties": False,
    }


CONCEPT_EXTRACTION_SCHEMA = _obj(
    {
        "concepts": {
            "type": "array",
            "description": (
                "Discrete concepts the passage teaches. "
                "Empty if the passage is boilerplate."
            ),
            "items": _obj(
                {
                    "name": {
                        "type": "string",
                        "description": (
                            "Canonical name, e.g. 'Support Vector Machine'. No sentences."
                        ),
                    },
                    "kind": {"type": "string", "enum": CONCEPT_KINDS},
                    "one_line_summary": {
                        "type": "string",
                        "description": (
                            "One sentence defining the concept, grounded in the passage."
                        ),
                    },
                    "salience": {
                        "type": "number",
                        "description": "0-1. How central this concept is to the passage.",
                    },
                }
            ),
        }
    }
)


CONCEPT_MERGE_SCHEMA = _obj(
    {
        "canonical_name": {"type": "string"},
        "aliases": {"type": "array", "items": {"type": "string"}},
        "kind": {"type": "string", "enum": CONCEPT_KINDS},
        "summary": {"type": "string", "description": "Two sentences at most."},
    }
)


FLASHCARD_SCHEMA = _obj(
    {
        "cards": {
            "type": "array",
            "items": _obj(
                {
                    "front": {"type": "string", "description": "Prompt side. A question or term."},
                    "back": {"type": "string", "description": "Answer side. Complete but concise."},
                    "hint": {"type": ["string", "null"]},
                    "difficulty": {"type": "integer", "description": "1 easiest to 5 hardest."},
                }
            ),
        }
    }
)


MCQ_SCHEMA = _obj(
    {
        "questions": {
            "type": "array",
            "items": _obj(
                {
                    "question": {"type": "string"},
                    "options": {
                        "type": "array",
                        "description": "Exactly 4 options. Exactly one is correct.",
                        "items": {"type": "string"},
                    },
                    "correct_index": {
                        "type": "integer",
                        "description": "0-based index into options.",
                    },
                    "explanation": {"type": "string"},
                    "difficulty": {"type": "integer"},
                }
            ),
        }
    }
)


FILL_BLANK_SCHEMA = _obj(
    {
        "questions": {
            "type": "array",
            "items": _obj(
                {
                    "prompt": {
                        "type": "string",
                        "description": "A sentence with exactly one blank written as _____.",
                    },
                    "answer": {"type": "string", "description": "The single canonical answer."},
                    "accepted_answers": {
                        "type": "array",
                        "description": "Other spellings, abbreviations, or equivalent wordings.",
                        "items": {"type": "string"},
                    },
                    "difficulty": {"type": "integer"},
                }
            ),
        }
    }
)


CONCEPTUAL_SCHEMA = _obj(
    {
        "questions": {
            "type": "array",
            "items": _obj(
                {
                    "question": {
                        "type": "string",
                        "description": "An open question requiring 2-4 sentences of explanation.",
                    },
                    "key_points": {
                        "type": "array",
                        "description": (
                            "2-4 points a full answer must contain. "
                            "This is the grading rubric."
                        ),
                        "items": {"type": "string"},
                    },
                    "model_answer": {"type": "string"},
                    "difficulty": {"type": "integer"},
                }
            ),
        }
    }
)


MATCH_PAIR_SCHEMA = _obj(
    {
        "pairs": {
            "type": "array",
            "items": _obj(
                {
                    "term": {"type": "string", "description": "Short label, ideally 1-4 words."},
                    "definition": {
                        "type": "string",
                        "description": "One short line. Must not repeat the term verbatim.",
                    },
                }
            ),
        }
    }
)


JUDGE_SCHEMA = _obj(
    {
        "score": {
            "type": "number",
            "description": "0.0 to 1.0. Fraction of the rubric the answer covers correctly.",
        },
        "verdict": {"type": "string", "enum": ["correct", "partial", "incorrect"]},
        "rationale": {
            "type": "string",
            "description": "One or two sentences addressed to the learner.",
        },
        "missing_points": {
            "type": "array",
            "description": "Rubric points the answer did not cover.",
            "items": {"type": "string"},
        },
        "factually_incorrect_claims": {
            "type": "array",
            "description": "Claims contradicting the grounding text. Empty if none.",
            "items": {"type": "string"},
        },
    }
)


ITEM_SCHEMAS = {
    "flashcard": (FLASHCARD_SCHEMA, "cards"),
    "mcq": (MCQ_SCHEMA, "questions"),
    "fill_blank": (FILL_BLANK_SCHEMA, "questions"),
    "conceptual": (CONCEPTUAL_SCHEMA, "questions"),
    "match_pair": (MATCH_PAIR_SCHEMA, "pairs"),
}
