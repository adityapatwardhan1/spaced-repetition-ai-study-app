"""Golden-file tests, one per supported format.

The golden files pin the exact block stream each parser produces, because the
chunker's section logic and every citation downstream depend on the heading
levels and page numbers being right, not just on the text coming through.
"""

import pytest

from app.ingest.parsers import (
    SUPPORTED_EXTENSIONS,
    ParsedDocument,
    UnsupportedFormat,
    guess_mime,
    parse_document,
    parse_docx,
    parse_odf,
    parse_pdf,
    parse_plaintext,
    parse_rtf,
    parse_text,
)


def as_json(doc: ParsedDocument) -> dict:
    return {
        "page_count": doc.page_count,
        "warnings": doc.warnings,
        "blocks": [{"level": b.level, "page": b.page, "text": b.text} for b in doc.blocks],
    }


def test_markdown_golden(fixtures_dir, golden):
    golden("markdown", as_json(parse_text(fixtures_dir / "lecture.md")))


def test_plaintext_golden(fixtures_dir, golden):
    golden("plaintext", as_json(parse_text(fixtures_dir / "plain.txt")))


def test_rtf_golden(fixtures_dir, golden):
    golden("rtf", as_json(parse_rtf(fixtures_dir / "notes.rtf")))


def test_docx_golden(built_docs, golden):
    golden("docx", as_json(parse_docx(built_docs["docx"])))


def test_odt_golden(built_docs, golden):
    golden("odt", as_json(parse_odf(built_docs["odt"])))


def test_pdf_golden(built_docs, golden):
    golden("pdf", as_json(parse_pdf(built_docs["pdf"])))


def test_markdown_heading_levels(fixtures_dir):
    doc = parse_text(fixtures_dir / "lecture.md")
    levels = [b.level for b in doc.blocks if b.level]
    assert levels == [1, 2, 3, 2]


def test_setext_headings_are_recognized(fixtures_dir):
    doc = parse_text(fixtures_dir / "plain.txt")
    headings = [(b.level, b.text) for b in doc.blocks if b.level]
    assert headings == [(1, "Study Notes"), (2, "Cross Entropy")]


def test_line_break_hyphenation_is_repaired(fixtures_dir):
    doc = parse_text(fixtures_dir / "plain.txt")
    body = " ".join(b.text for b in doc.blocks if not b.level)
    assert "Hyphenation" in body
    assert "Hyphen- ation" not in body


def test_odt_keeps_document_order(built_docs):
    """Headings must stay attached to the prose that follows them."""
    doc = parse_odf(built_docs["odt"])
    levels = [b.level for b in doc.blocks]
    assert levels == [1, 0, 2, 0, 0]


def test_pdf_records_page_numbers(built_docs):
    doc = parse_pdf(built_docs["pdf"])
    assert doc.page_count == 2
    assert {b.page for b in doc.blocks} == {1, 2}
    assert all(b.page is not None for b in doc.blocks)


def test_pdf_infers_headings_from_layout(built_docs):
    doc = parse_pdf(built_docs["pdf"])
    headings = [b.text for b in doc.blocks if b.level]
    assert headings == ["CHAPTER 1 OPTIMIZATION", "1.1 Learning Rate"]


def test_scanned_pdf_runs_ocr_or_warns(built_docs, monkeypatch):
    from app.ingest import parsers
    from app.ingest.ocr import OcrPage, OcrResult

    monkeypatch.setattr(
        parsers,
        "ocr_path",
        lambda _path: OcrResult(
            pages=[OcrPage(text="Recovered scan text about kernels.", confidence=0.7, page=1)],
            engine="tesseract",
        ),
    )
    doc = parse_pdf(built_docs["scanned_pdf"])
    assert doc.warnings, "a text-free PDF should produce a warning"
    assert any("ocr" in w.lower() or "scanned" in w.lower() for w in doc.warnings)
    assert any("kernels" in b.text.lower() for b in doc.blocks)


def test_docx_table_becomes_a_block(built_docs):
    doc = parse_docx(built_docs["docx"])
    assert any("Symbol | Meaning" in b.text for b in doc.blocks)


def test_plaintext_entry_point_matches_file_parsing(fixtures_dir):
    raw = (fixtures_dir / "lecture.md").read_text(encoding="utf-8")
    assert as_json(parse_plaintext(raw)) == as_json(parse_text(fixtures_dir / "lecture.md"))


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("a.txt", "text/plain"),
        ("a.md", "text/markdown"),
        ("a.pdf", "application/pdf"),
        ("a.PDF", "application/pdf"),
        ("a.odt", "application/vnd.oasis.opendocument.text"),
        ("a.rtf", "application/rtf"),
    ],
)
def test_guess_mime_by_extension(filename, expected):
    assert guess_mime(filename) == expected


def test_guess_mime_falls_back_to_provided_type():
    assert guess_mime("scan", "application/pdf") == "application/pdf"


def test_guess_mime_rejects_unknown_types():
    with pytest.raises(UnsupportedFormat) as excinfo:
        guess_mime("model.safetensors")
    # The message is user-facing, so it should say what is accepted.
    assert ".pdf" in str(excinfo.value)


def test_every_supported_extension_has_a_parser():
    for extension in SUPPORTED_EXTENSIONS:
        mime = guess_mime(f"file{extension}")
        assert mime, extension


def test_parse_document_rejects_unknown_mime(built_docs):
    with pytest.raises(UnsupportedFormat):
        parse_document(built_docs["pdf"], "application/x-unknown")
