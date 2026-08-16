"""OCR for image uploads and scanned PDFs (including handwritten notes)."""

from pathlib import Path

import pytest

from app.ingest.ocr import OcrPage, OcrResult, confidence_warning, merge_ocr_pages


def test_image_mime_types_are_supported():
    from app.ingest.parsers import EXTENSION_MIME, guess_mime

    assert guess_mime("notes.png") == "image/png"
    assert guess_mime("notes.jpg") == "image/jpeg"
    assert guess_mime("notes.jpeg") == "image/jpeg"
    assert guess_mime("notes.webp") == "image/webp"
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        assert ext in EXTENSION_MIME


def test_parse_image_uses_ocr(tmp_path, monkeypatch):
    from app.ingest import parsers

    image = tmp_path / "handwritten.png"
    image.write_bytes(b"fake-png-bytes")

    def fake_ocr(path: Path, **_kwargs):
        assert path == image
        return OcrResult(
            pages=[OcrPage(text="Bayes theorem relates prior and likelihood.", confidence=0.82, page=1)],
            engine="tesseract",
        )

    monkeypatch.setattr(parsers, "ocr_path", fake_ocr)
    doc = parsers.parse_image(image)
    assert "Bayes theorem" in " ".join(b.text for b in doc.blocks)
    assert doc.page_count == 1
    assert any("ocr" in w.lower() for w in doc.warnings)


def test_low_ocr_confidence_adds_a_warning():
    warning = confidence_warning(0.35)
    assert warning is not None
    assert "confidence" in warning.lower() or "ocr" in warning.lower()


def test_high_ocr_confidence_does_not_warn():
    assert confidence_warning(0.9) is None


def test_scanned_pdf_runs_ocr_instead_of_giving_up(tmp_path, monkeypatch):
    from app.ingest import parsers

    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-fake")

    monkeypatch.setattr(
        parsers,
        "_extract_pdf_pages",
        lambda _path: ["", ""],  # two empty pages → looks scanned
    )

    def fake_ocr(path: Path, **_kwargs):
        return OcrResult(
            pages=[
                OcrPage(text="Page one of my notes on entropy.", confidence=0.7, page=1),
                OcrPage(text="Page two covers mutual information.", confidence=0.65, page=2),
            ],
            engine="tesseract",
        )

    monkeypatch.setattr(parsers, "ocr_path", fake_ocr)
    doc = parsers.parse_pdf(pdf)
    texts = " ".join(b.text for b in doc.blocks)
    assert "entropy" in texts
    assert "mutual information" in texts
    assert any("ocr" in w.lower() for w in doc.warnings)


def test_merge_ocr_pages_preserves_page_numbers():
    result = merge_ocr_pages(
        [
            OcrPage(text="First", confidence=0.9, page=1),
            OcrPage(text="Second", confidence=0.8, page=2),
        ]
    )
    assert [p.page for p in result.pages] == [1, 2]
    assert result.mean_confidence == pytest.approx(0.85)


def test_vision_ocr_is_used_when_configured(monkeypatch, tmp_path):
    from app.ingest import ocr as ocr_mod

    monkeypatch.setattr(ocr_mod.settings, "ocr_engine", "vision")

    called = {"vision": False}

    def fake_vision(path: Path, **_kwargs):
        called["vision"] = True
        return OcrResult(
            pages=[OcrPage(text="Handwritten: gradient descent", confidence=0.88, page=1)],
            engine="vision",
        )

    monkeypatch.setattr(ocr_mod, "_ocr_with_vision", fake_vision)
    monkeypatch.setattr(
        ocr_mod,
        "_ocr_with_tesseract",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("tesseract must not run")),
    )

    image = tmp_path / "notes.jpg"
    image.write_bytes(b"jpeg")
    result = ocr_mod.ocr_path(image)
    assert called["vision"]
    assert "gradient descent" in result.text


def test_tesseract_unavailable_falls_back_to_vision(monkeypatch, tmp_path):
    from app.ingest import ocr as ocr_mod

    monkeypatch.setattr(ocr_mod.settings, "ocr_engine", "auto")
    monkeypatch.setattr(
        ocr_mod,
        "_ocr_with_tesseract",
        lambda *_a, **_k: (_ for _ in ()).throw(ocr_mod.OcrUnavailable("no tesseract")),
    )

    def fake_vision(path: Path, **_kwargs):
        return OcrResult(
            pages=[OcrPage(text="Recovered via vision", confidence=0.7, page=1)],
            engine="vision",
        )

    monkeypatch.setattr(ocr_mod, "_ocr_with_vision", fake_vision)
    result = ocr_mod.ocr_path(tmp_path / "x.png")
    assert result.engine == "vision"
    assert "Recovered" in result.text


def test_empty_ocr_result_is_an_error(monkeypatch, tmp_path):
    from app.ingest.parsers import ParseError, parse_image

    blank = tmp_path / "blank.png"
    blank.write_bytes(b"png")
    monkeypatch.setattr(
        "app.ingest.parsers.ocr_path",
        lambda *_a, **_k: OcrResult(pages=[], engine="tesseract"),
    )
    with pytest.raises(ParseError, match="OCR|text|empty"):
        parse_image(blank)
