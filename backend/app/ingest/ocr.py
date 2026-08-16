"""OCR for images and scanned PDFs, including handwritten notes.

Engines:
- ``tesseract`` — local, good for printed scans
- ``vision`` — OpenRouter vision model, better for handwriting
- ``auto`` — try tesseract first; fall back to vision if unavailable or empty

Confidence below ``ocr_confidence_warn_below`` surfaces a user-facing warning
so weak handwriting reads are not silently trusted.
"""

from __future__ import annotations

import base64
import logging
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path

from app.config import settings

log = logging.getLogger(__name__)


class OcrUnavailable(RuntimeError):
    pass


class OcrError(RuntimeError):
    pass


@dataclass
class OcrPage:
    text: str
    confidence: float  # 0-1
    page: int = 1


@dataclass
class OcrResult:
    pages: list[OcrPage] = field(default_factory=list)
    engine: str = "tesseract"

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text.strip())

    @property
    def mean_confidence(self) -> float:
        if not self.pages:
            return 0.0
        return sum(p.confidence for p in self.pages) / len(self.pages)


def confidence_warning(mean_confidence: float) -> str | None:
    threshold = settings.ocr_confidence_warn_below
    if mean_confidence >= threshold:
        return None
    return (
        f"OCR confidence was low ({mean_confidence:.0%}). Handwriting and blurry "
        "scans may be misread — skim the extracted text before studying."
    )


def merge_ocr_pages(pages: list[OcrPage], *, engine: str = "tesseract") -> OcrResult:
    return OcrResult(pages=list(pages), engine=engine)


def ocr_path(path: Path) -> OcrResult:
    """Run OCR on an image or PDF path using the configured engine."""
    engine = (settings.ocr_engine or "auto").lower()
    if engine == "vision":
        return _ocr_with_vision(path)
    if engine == "tesseract":
        return _ocr_with_tesseract(path)
    # auto
    try:
        result = _ocr_with_tesseract(path)
        if result.text.strip():
            return result
        log.info("Tesseract returned no text for %s; trying vision OCR", path.name)
    except OcrUnavailable as exc:
        log.info("Tesseract unavailable (%s); trying vision OCR", exc)
    return _ocr_with_vision(path)


def _ocr_with_tesseract(path: Path) -> OcrResult:
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise OcrUnavailable("pytesseract/Pillow are not installed") from exc

    try:
        pytesseract.get_tesseract_version()
    except Exception as exc:
        raise OcrUnavailable(f"tesseract binary not found: {exc}") from exc

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _tesseract_pdf(path, pytesseract, Image)

    try:
        image = Image.open(path)
    except Exception as exc:
        raise OcrError(f"Could not open image {path.name}: {exc}") from exc

    data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
    text = pytesseract.image_to_string(image).strip()
    conf = _mean_tesseract_confidence(data)
    return OcrResult(pages=[OcrPage(text=text, confidence=conf, page=1)], engine="tesseract")


def _tesseract_pdf(path: Path, pytesseract, Image) -> OcrResult:
    try:
        from pdf2image import convert_from_path
    except ImportError as exc:  # pragma: no cover
        raise OcrUnavailable("pdf2image is not installed") from exc

    try:
        images = convert_from_path(str(path), dpi=settings.ocr_dpi)
    except Exception as exc:
        raise OcrError(f"Could not rasterize PDF for OCR: {exc}") from exc

    pages: list[OcrPage] = []
    for index, image in enumerate(images, start=1):
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        text = pytesseract.image_to_string(image).strip()
        pages.append(
            OcrPage(text=text, confidence=_mean_tesseract_confidence(data), page=index)
        )
    return OcrResult(pages=pages, engine="tesseract")


def _mean_tesseract_confidence(data: dict) -> float:
    scores = []
    for raw in data.get("conf", []):
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value >= 0:
            scores.append(value / 100.0)
    if not scores:
        return 0.5
    return sum(scores) / len(scores)


def _ocr_with_vision(path: Path) -> OcrResult:
    """Ask a vision-capable OpenRouter model to transcribe the page(s)."""
    from app.llm import LLMError, get_client

    suffix = path.suffix.lower()
    client = get_client()
    model = settings.openrouter_model_ocr

    if suffix == ".pdf":
        try:
            from pdf2image import convert_from_path
        except ImportError as exc:  # pragma: no cover
            raise OcrUnavailable("pdf2image is required for PDF vision OCR") from exc
        try:
            images = convert_from_path(str(path), dpi=settings.ocr_dpi)
        except Exception as exc:
            raise OcrError(f"Could not rasterize PDF for vision OCR: {exc}") from exc
        pages: list[OcrPage] = []
        for index, image in enumerate(images, start=1):
            import io

            buf = io.BytesIO()
            image.save(buf, format="PNG")
            pages.append(_vision_transcribe(client, model, buf.getvalue(), "image/png", index))
        return OcrResult(pages=pages, engine="vision")

    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    data = path.read_bytes()
    page = _vision_transcribe(client, model, data, mime, 1)
    return OcrResult(pages=[page], engine="vision")


def _vision_transcribe(client, model: str, data: bytes, mime: str, page: int) -> OcrPage:
    from app.llm import LLMError

    b64 = base64.b64encode(data).decode("ascii")
    data_url = f"data:{mime};base64,{b64}"
    system = (
        "You are an OCR engine for student notes. Transcribe ALL readable text "
        "exactly, including handwriting. Preserve line breaks for lists and "
        "headings. Do not summarize or correct content. If nothing is readable, "
        "reply with an empty string."
    )
    user = [
        {
            "type": "text",
            "text": f"Transcribe page {page}. Return only the transcribed text.",
        },
        {"type": "image_url", "image_url": {"url": data_url}},
    ]
    try:
        # Vision models need a multimodal user message; use the raw chat path.
        result = client.chat_multimodal(
            model=model,
            system=system,
            user_content=user,
            temperature=0.0,
        )
    except AttributeError:
        # Fallback if the client has not been extended yet — raise clearly.
        raise OcrUnavailable("LLM client does not support multimodal OCR") from None
    except LLMError as exc:
        raise OcrError(f"Vision OCR failed: {exc}") from exc

    text = (result.content or "").strip()
    # Vision APIs rarely return a confidence; treat a non-empty read as moderate.
    confidence = 0.75 if text else 0.0
    return OcrPage(text=text, confidence=confidence, page=page)
