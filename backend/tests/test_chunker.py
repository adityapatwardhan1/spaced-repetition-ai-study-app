"""Chunk boundary tests.

Retrieval quality lives or dies on these boundaries: a definition split across
two chunks is a definition neither chunk can answer.
"""

from app.ingest.chunker import (
    MIN_CHUNK_TOKENS,
    OVERLAP_RATIO,
    chunk_blocks,
    count_tokens,
    split_sentences,
)
from app.ingest.parsers import Block

SENTENCE = "Gradient descent minimizes a differentiable loss function by iteration. "


def body(sentences: int, marker: str = "") -> str:
    return "".join(f"{marker}{SENTENCE}" for _ in range(sentences)).strip()


def test_splits_on_heading_boundaries():
    chunks = chunk_blocks(
        [
            Block("Chapter One", level=1),
            Block("Alpha text about the first idea.", level=0),
            Block("Chapter Two", level=1),
            Block("Beta text about the second idea.", level=0),
        ]
    )
    assert len(chunks) == 2
    assert "Alpha" in chunks[0].text and "Beta" not in chunks[0].text
    assert chunks[0].metadata["section_title"] == "Chapter One"
    assert chunks[1].metadata["section_title"] == "Chapter Two"


def test_heading_path_is_nested_and_prefixed():
    chunks = chunk_blocks(
        [
            Block("Machine Learning", level=1),
            Block("Optimization", level=2),
            Block("Momentum", level=3),
            Block("Momentum accumulates a velocity vector across steps.", level=0),
        ]
    )
    assert len(chunks) == 1
    assert chunks[0].metadata["heading_path"] == ["Machine Learning", "Optimization", "Momentum"]
    # The path is prepended to the embedded text so retrieval sees the context.
    assert chunks[0].text.startswith("Machine Learning > Optimization > Momentum")


def test_shallower_heading_pops_the_path():
    chunks = chunk_blocks(
        [
            Block("Part One", level=1),
            Block("Deep Section", level=2),
            Block("Text under the deep section.", level=0),
            Block("Part Two", level=1),
            Block("Text under part two.", level=0),
        ]
    )
    assert chunks[-1].metadata["heading_path"] == ["Part Two"]


def test_content_before_any_heading_is_kept():
    chunks = chunk_blocks(
        [
            Block("A preamble paragraph with no heading above it.", level=0),
            Block("First Heading", level=1),
            Block("Body under the heading.", level=0),
        ]
    )
    assert chunks[0].metadata["heading_path"] == []
    assert "preamble" in chunks[0].text


def test_long_section_splits_into_multiple_chunks():
    target = 100
    chunks = chunk_blocks([Block(body(40), level=0)], target_tokens=target)
    assert len(chunks) > 1
    for chunk in chunks:
        # Overlap is added on top of the budget, so allow the packing slack.
        assert chunk.token_count <= target * (1 + OVERLAP_RATIO) + 20


def test_chunks_never_split_mid_sentence():
    chunks = chunk_blocks([Block(body(30), level=0)], target_tokens=90)
    for chunk in chunks:
        assert chunk.text.rstrip().endswith(".")


def test_consecutive_chunks_overlap():
    chunks = chunk_blocks([Block(body(30), level=0)], target_tokens=90)
    assert len(chunks) > 1
    first_tail = split_sentences(chunks[0].text)[-1]
    assert first_tail in chunks[1].text


def test_ordinals_are_contiguous_across_sections():
    chunks = chunk_blocks(
        [
            Block("One", level=1),
            Block(body(20), level=0),
            Block("Two", level=1),
            Block(body(20), level=0),
        ],
        target_tokens=80,
    )
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))


def test_oversized_single_sentence_is_hard_split():
    monster = " ".join(f"word{i}" for i in range(2000))
    chunks = chunk_blocks([Block(monster, level=0)], target_tokens=100)
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.token_count <= 200


def test_trailing_scrap_is_folded_into_previous_chunk():
    text = body(20) + " Tiny tail."
    chunks = chunk_blocks([Block(text, level=0)], target_tokens=90)
    assert chunks[-1].text.endswith("Tiny tail.")
    assert chunks[-1].token_count > MIN_CHUNK_TOKENS


def test_short_document_yields_one_chunk_below_the_minimum():
    """A genuinely tiny document still has to produce something studyable."""
    chunks = chunk_blocks([Block("Entropy measures uncertainty.", level=0)])
    assert len(chunks) == 1
    assert chunks[0].text == "Entropy measures uncertainty."


def test_empty_and_heading_only_input_yields_nothing():
    assert chunk_blocks([]) == []
    assert chunk_blocks([Block("Heading With No Body", level=1)]) == []


def test_page_number_propagates_to_metadata():
    chunks = chunk_blocks(
        [
            Block("Section", level=1),
            Block("Text from page seven.", level=0, page=7),
        ]
    )
    assert chunks[0].metadata["page"] == 7


def test_token_count_is_recorded_for_the_stored_text():
    chunks = chunk_blocks([Block("Heading", level=1), Block(body(5), level=0)])
    for chunk in chunks:
        assert chunk.token_count == count_tokens(chunk.text)


def test_sentence_splitter_keeps_abbreviations_and_decimals_together():
    text = "The rate was 0.001 at step 5. Accuracy improved."
    assert split_sentences(text) == ["The rate was 0.001 at step 5.", "Accuracy improved."]


def test_sentence_splitter_treats_blank_lines_as_boundaries():
    assert split_sentences("first line\n\nsecond line") == ["first line", "second line"]
