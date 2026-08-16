"""Structure-aware chunking.

Sections are formed on heading boundaries first, then packed into token-bounded
chunks with sentence-aligned overlap. Splitting mid-sentence would put half a
definition in one chunk and half in another, which wrecks retrieval quality for
exactly the definitional content this app cares about.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache

from app.ingest.parsers import Block

TARGET_TOKENS = 800
OVERLAP_RATIO = 0.15
MIN_CHUNK_TOKENS = 40


@dataclass
class TextChunk:
    text: str
    ordinal: int
    token_count: int
    metadata: dict = field(default_factory=dict)


@lru_cache(maxsize=1)
def _encoder():
    try:
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # pragma: no cover - offline fallback
        return None


def count_tokens(text: str) -> int:
    enc = _encoder()
    if enc is None:
        # ~4 characters per token is close enough for budgeting when tiktoken
        # cannot download its vocabulary.
        return max(1, len(text) // 4)
    return len(enc.encode(text, disallowed_special=()))


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])|\n{2,}")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_END.split(text) if p and p.strip()]
    return parts or ([text.strip()] if text.strip() else [])


@dataclass
class _Section:
    heading_path: list[str]
    blocks: list[Block] = field(default_factory=list)

    @property
    def page(self) -> int | None:
        for block in self.blocks:
            if block.page is not None:
                return block.page
        return None


def _sections(blocks: list[Block]) -> list[_Section]:
    sections: list[_Section] = []
    path: list[str] = []
    current = _Section(heading_path=[])

    for block in blocks:
        if block.level > 0:
            if current.blocks:
                sections.append(current)
            # A level-N heading replaces everything at depth N and below.
            path = path[: block.level - 1]
            while len(path) < block.level - 1:
                path.append("")
            path.append(block.text)
            current = _Section(heading_path=[p for p in path if p])
        else:
            current.blocks.append(block)

    if current.blocks:
        sections.append(current)
    return sections


def chunk_blocks(blocks: list[Block], *, target_tokens: int = TARGET_TOKENS) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for section in _sections(blocks):
        chunks.extend(
            _chunk_section(section, target_tokens=target_tokens, start_ordinal=len(chunks))
        )
    return chunks


def _chunk_section(
    section: _Section, *, target_tokens: int, start_ordinal: int
) -> list[TextChunk]:
    body = "\n\n".join(b.text for b in section.blocks).strip()
    if not body:
        return []

    overlap_tokens = int(target_tokens * OVERLAP_RATIO)
    prefix = " > ".join(section.heading_path)
    metadata = {
        "heading_path": section.heading_path,
        "section_title": section.heading_path[-1] if section.heading_path else None,
        "page": section.page,
    }

    chunks: list[TextChunk] = []

    def emit(sentence_list: list[str]) -> None:
        text = " ".join(sentence_list).strip()
        if not text:
            return
        full = f"{prefix}\n\n{text}" if prefix else text
        chunks.append(
            TextChunk(
                text=full,
                ordinal=start_ordinal + len(chunks),
                token_count=count_tokens(full),
                metadata=dict(metadata),
            )
        )

    buffer: list[str] = []
    buffer_tokens = 0

    for sentence in split_sentences(body):
        sentence_tokens = count_tokens(sentence)

        # A single oversized sentence (tables, dense lists) gets hard-split.
        if sentence_tokens > target_tokens:
            if buffer:
                emit(buffer)
                buffer, buffer_tokens = [], 0
            for piece in _hard_split(sentence, target_tokens):
                emit([piece])
            continue

        if buffer_tokens + sentence_tokens > target_tokens and buffer:
            emit(buffer)
            buffer, buffer_tokens = _tail_overlap(buffer, overlap_tokens)

        buffer.append(sentence)
        buffer_tokens += sentence_tokens

    if buffer:
        # Avoid emitting a scrap; fold it into the previous chunk instead. Only
        # within this section, or a short closing paragraph would end up filed
        # under the previous heading.
        if buffer_tokens < MIN_CHUNK_TOKENS and chunks:
            last = chunks[-1]
            merged = f"{last.text} {' '.join(buffer)}".strip()
            chunks[-1] = TextChunk(
                text=merged,
                ordinal=last.ordinal,
                token_count=count_tokens(merged),
                metadata=last.metadata,
            )
        else:
            emit(buffer)

    return chunks


def _tail_overlap(buffer: list[str], overlap_tokens: int) -> tuple[list[str], int]:
    """Carry the last few sentences into the next chunk so context spans the seam."""
    if overlap_tokens <= 0:
        return [], 0
    tail: list[str] = []
    total = 0
    for sentence in reversed(buffer):
        tokens = count_tokens(sentence)
        if total + tokens > overlap_tokens and tail:
            break
        tail.insert(0, sentence)
        total += tokens
    return tail, total


def _hard_split(text: str, target_tokens: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    # Approximate words-per-chunk from the observed token density.
    density = max(1.0, count_tokens(text) / len(words))
    per_chunk = max(1, int(target_tokens / density))
    return [" ".join(words[i : i + per_chunk]) for i in range(0, len(words), per_chunk)]
