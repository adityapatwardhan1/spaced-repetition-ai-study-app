from enum import StrEnum


class SourceKind(StrEnum):
    source = "source"
    notes = "notes"


class SourceStatus(StrEnum):
    pending = "pending"
    parsing = "parsing"
    embedding = "embedding"
    extracting = "extracting"
    ready = "ready"
    failed = "failed"


class ConceptKind(StrEnum):
    term = "term"
    technique = "technique"
    theorem = "theorem"
    process = "process"
    other = "other"


class ItemKind(StrEnum):
    flashcard = "flashcard"
    mcq = "mcq"
    fill_blank = "fill_blank"
    conceptual = "conceptual"
    match_pair = "match_pair"


class SessionMode(StrEnum):
    flashcards = "flashcards"
    quiz = "quiz"
    match = "match"
    learn = "learn"


class BankMode(StrEnum):
    """How a session draws from the study-set item bank.

    bank  - only existing items (never call the model)
    mixed - half from the bank, half newly generated (new ones are appended)
    fresh - all newly generated and appended to the bank
    """

    bank = "bank"
    mixed = "mixed"
    fresh = "fresh"


class Grader(StrEnum):
    exact = "exact"
    fuzzy = "fuzzy"
    llm = "llm"
    self_rated = "self_rated"
    override = "override"


class JobKind(StrEnum):
    ingest_source = "ingest_source"
    extract_concepts = "extract_concepts"
    generate_items = "generate_items"


class JobStatus(StrEnum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


# Which item kinds each session mode is allowed to draw from.
MODE_ITEM_KINDS: dict[SessionMode, tuple[ItemKind, ...]] = {
    SessionMode.flashcards: (ItemKind.flashcard,),
    SessionMode.quiz: (ItemKind.mcq, ItemKind.fill_blank, ItemKind.conceptual),
    SessionMode.match: (ItemKind.match_pair,),
    SessionMode.learn: (ItemKind.fill_blank, ItemKind.conceptual),
}
