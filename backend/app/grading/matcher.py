"""Deterministic answer matching.

This runs before any LLM call. Most short answers are either exactly right or a
trivial variation, and paying a model to confirm that is slow and expensive.
"""

import re
import unicodedata
from difflib import SequenceMatcher

FUZZY_THRESHOLD = 0.9

ARTICLES = {"a", "an", "the"}
FILLER = {"is", "are", "was", "were", "of", "to", "in", "for", "and", "or"}

# Written forms of small numbers, since "two" and "2" are the same answer.
NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10", "eleven": "11", "twelve": "12",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().strip()
    text = re.sub(r"[^\w\s%+-]", " ", text)
    tokens = [NUMBER_WORDS.get(t, t) for t in text.split()]
    tokens = [t for t in tokens if t not in ARTICLES]
    return " ".join(tokens).strip()


def strip_filler(text: str) -> str:
    return " ".join(t for t in text.split() if t not in FILLER)


# Plurals where the "es" is the whole suffix: class/classes, box/boxes, batch/batches.
_ES_PLURAL = ("ses", "xes", "zes", "ches", "shes", "sses")


def singularize(text: str) -> str:
    """Crude suffix stemmer.

    It only has to fold both sides of a comparison the same way, so being wrong
    about irregular plurals costs nothing as long as it is wrong consistently.
    """
    words = []
    for word in text.split():
        if len(word) > 3 and word.endswith("ies"):
            words.append(word[:-3] + "y")
        elif len(word) > 4 and word.endswith(_ES_PLURAL):
            words.append(word[:-2])
        elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            words.append(word[:-1])
        else:
            words.append(word)
    return " ".join(words)


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def match_answer(
    response: str, accepted: list[str], *, threshold: float = FUZZY_THRESHOLD
) -> tuple[bool, str | None, float]:
    """Try to match a free-text answer deterministically.

    Returns (matched, grader_name, score). grader_name is None when the answer
    could not be confidently resolved and should escalate to the judge.
    """
    candidate = normalize(response)
    if not candidate:
        return False, "exact", 0.0

    variants = [normalize(a) for a in accepted if a and a.strip()]
    variants = [v for v in variants if v]
    if not variants:
        return False, None, 0.0

    if candidate in variants:
        return True, "exact", 1.0

    reduced = singularize(strip_filler(candidate))
    for variant in variants:
        if reduced == singularize(strip_filler(variant)):
            return True, "exact", 1.0

    best = max((similarity(candidate, v) for v in variants), default=0.0)
    if best >= threshold:
        return True, "fuzzy", 1.0

    # A clearly unrelated answer is wrong; a near miss deserves a judge's look,
    # because it is often a correct synonym the item author did not anticipate.
    if best < 0.45 and not _shares_key_token(candidate, variants):
        return False, "fuzzy", 0.0

    return False, None, best


def _shares_key_token(candidate: str, variants: list[str]) -> bool:
    cand_tokens = {t for t in singularize(strip_filler(candidate)).split() if len(t) > 3}
    for variant in variants:
        var_tokens = {t for t in singularize(strip_filler(variant)).split() if len(t) > 3}
        if cand_tokens & var_tokens:
            return True
    return False
