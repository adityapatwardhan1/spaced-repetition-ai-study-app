"""Document parsers producing a normalized block stream.

Every parser returns a list of Block. Keeping heading structure explicit lets the
chunker split on real section boundaries instead of arbitrary character counts,
and lets retrieved context be cited back with a heading path.
"""

import logging
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.ingest.ocr import (
    OcrError,
    OcrUnavailable,
    confidence_warning,
    ocr_path,
)

log = logging.getLogger(__name__)

# A page yielding fewer than this many characters is probably an image scan.
SCANNED_PAGE_CHAR_THRESHOLD = 40
# If this fraction of pages look empty, warn that the PDF may need OCR.
SCANNED_PDF_RATIO = 0.5


class UnsupportedFormat(ValueError):
    pass


class ParseError(RuntimeError):
    pass


@dataclass
class Block:
    text: str
    level: int = 0  # 0 = body text, 1-6 = heading level
    page: int | None = None


@dataclass
class ParsedDocument:
    blocks: list[Block] = field(default_factory=list)
    page_count: int | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)


EXTENSION_MIME = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".rtf": "application/rtf",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

SUPPORTED_EXTENSIONS = tuple(EXTENSION_MIME)


def guess_mime(filename: str, provided: str | None = None) -> str:
    ext = Path(filename).suffix.lower()
    if ext in EXTENSION_MIME:
        return EXTENSION_MIME[ext]
    if provided and provided != "application/octet-stream":
        return provided
    raise UnsupportedFormat(
        f"Unsupported file type {ext or filename!r}. "
        f"Supported: {', '.join(SUPPORTED_EXTENSIONS)}"
    )


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\ufeff", "")
    # De-hyphenate words broken across line wraps.
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# --------------------------------------------------------------------------- text


def parse_text(path: Path) -> ParsedDocument:
    raw = path.read_bytes()
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ParseError("Could not decode file as text")
    return ParsedDocument(blocks=_blocks_from_markdown(_normalize(text)))


def _blocks_from_markdown(text: str) -> list[Block]:
    blocks: list[Block] = []
    buffer: list[str] = []

    def flush():
        if buffer:
            body = "\n".join(buffer).strip()
            if body:
                blocks.append(Block(text=body, level=0))
            buffer.clear()

    for line in text.split("\n"):
        heading = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if heading:
            flush()
            blocks.append(Block(text=heading.group(2).strip(), level=len(heading.group(1))))
            continue
        # Setext-style underlines (=== / ---) promote the previous line to a heading.
        if buffer and re.fullmatch(r"(=|-){3,}", line.strip()):
            title = buffer.pop().strip()
            flush()
            if title:
                blocks.append(Block(text=title, level=1 if line.strip()[0] == "=" else 2))
            continue
        if line.strip():
            buffer.append(line.strip())
        else:
            flush()
    flush()
    return blocks


# --------------------------------------------------------------------------- pdf


def _extract_pdf_pages(path: Path) -> list[str]:
    """Extract native text per page; may be empty for scanned PDFs."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise ParseError(f"Could not read PDF: {exc}") from exc

    sparse = sum(1 for p in pages if len(p.strip()) < SCANNED_PAGE_CHAR_THRESHOLD)
    if pages and sparse / len(pages) > SCANNED_PDF_RATIO:
        plumbed = _parse_pdf_plumber(path)
        if plumbed and sum(len(p.strip()) for p in plumbed) > sum(len(p.strip()) for p in pages):
            pages = plumbed
    return pages


def parse_pdf(path: Path) -> ParsedDocument:
    doc = ParsedDocument()
    pages = _extract_pdf_pages(path)
    doc.page_count = len(pages)
    sparse = sum(1 for p in pages if len(p.strip()) < SCANNED_PAGE_CHAR_THRESHOLD)

    if pages and sparse / len(pages) > SCANNED_PDF_RATIO:
        ocr_doc = _ocr_into_document(path, scanned=True)
        if ocr_doc.blocks:
            return ocr_doc
        doc.warnings.extend(ocr_doc.warnings)
        doc.warnings.append(
            f"{sparse} of {len(pages)} pages contained almost no extractable text. "
            "OCR could not recover usable text from this scanned PDF."
        )

    for index, page_text in enumerate(pages, start=1):
        cleaned = _normalize(page_text)
        if not cleaned:
            continue
        for block in _blocks_from_pdf_page(cleaned):
            block.page = index
            doc.blocks.append(block)

    if not doc.blocks:
        doc.warnings.append("No extractable text found in this PDF.")
    return doc


def parse_image(path: Path) -> ParsedDocument:
    """OCR a photo or scan of notes (including handwriting)."""
    return _ocr_into_document(path, scanned=False)


def _ocr_into_document(path: Path, *, scanned: bool) -> ParsedDocument:
    doc = ParsedDocument()
    try:
        result = ocr_path(path)
    except OcrUnavailable as exc:
        doc.warnings.append(f"OCR unavailable: {exc}")
        return doc
    except OcrError as exc:
        if scanned:
            # Scanned PDFs used to warn and continue; keep that soft-fail path.
            doc.warnings.append(f"OCR failed on scanned PDF: {exc}")
            return doc
        raise ParseError(str(exc)) from exc

    if not result.text.strip():
        if scanned:
            doc.warnings.append("OCR produced no text from this scanned PDF.")
            return doc
        raise ParseError(
            "OCR produced no text. The image may be blank, too blurry, or unsupported."
        )

    doc.page_count = len(result.pages) or 1
    if scanned:
        doc.warnings.append(
            f"Ran OCR ({result.engine}) on this scanned PDF because native text extraction failed."
        )
    else:
        doc.warnings.append(f"Text extracted via OCR ({result.engine}).")

    warn = confidence_warning(result.mean_confidence)
    if warn:
        doc.warnings.append(warn)

    for page in result.pages:
        cleaned = _normalize(page.text)
        if not cleaned:
            continue
        for block in _blocks_from_pdf_page(cleaned):
            block.page = page.page
            doc.blocks.append(block)
    return doc


def _parse_pdf_plumber(path: Path) -> list[str]:
    try:
        import pdfplumber
    except ImportError:  # pragma: no cover
        return []
    try:
        with pdfplumber.open(str(path)) as pdf:
            return [(page.extract_text() or "") for page in pdf.pages]
    except Exception as exc:
        log.warning("pdfplumber fallback failed for %s: %s", path.name, exc)
        return []


def _blocks_from_pdf_page(text: str) -> list[Block]:
    """PDFs carry no heading metadata, so infer them from short title-ish lines."""
    blocks: list[Block] = []
    buffer: list[str] = []

    def flush():
        if buffer:
            body = " ".join(buffer).strip()
            if body:
                blocks.append(Block(text=body, level=0))
            buffer.clear()

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if _looks_like_heading(stripped):
            flush()
            blocks.append(Block(text=stripped, level=2))
        else:
            buffer.append(stripped)
    flush()
    return blocks


def _looks_like_heading(line: str) -> bool:
    if len(line) > 90 or line.endswith((".", ",", ";", ":")):
        return False
    words = line.split()
    if not (1 <= len(words) <= 12):
        return False
    if re.match(r"^(chapter|section|part|appendix|unit|lecture)\b", line, re.I):
        return True
    if re.match(r"^\d+(\.\d+)*\s+\S", line):
        return True
    letters = [c for c in line if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        return True
    return False


# --------------------------------------------------------------------------- docx


def parse_docx(path: Path) -> ParsedDocument:
    import docx

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise ParseError(f"Could not read DOCX: {exc}") from exc

    blocks: list[Block] = []
    for para in document.paragraphs:
        text = _normalize(para.text)
        if not text:
            continue
        blocks.append(Block(text=text, level=_docx_heading_level(para)))

    for table in document.tables:
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            blocks.append(Block(text="\n".join(rows), level=0))

    return ParsedDocument(blocks=blocks)


def _docx_heading_level(paragraph) -> int:
    style = (getattr(paragraph.style, "name", "") or "").lower()
    if style.startswith("heading"):
        match = re.search(r"(\d)", style)
        return int(match.group(1)) if match else 1
    if style in {"title", "subtitle"}:
        return 1
    return 0


# --------------------------------------------------------------------------- odf


def parse_odf(path: Path) -> ParsedDocument:
    from odf import table as odf_table
    from odf import teletype
    from odf.opendocument import load

    try:
        document = load(str(path))
    except Exception as exc:
        raise ParseError(f"Could not read OpenDocument file: {exc}") from exc

    blocks: list[Block] = []

    # Walk the body in document order. Collecting all headings and then all
    # paragraphs would be simpler but would detach every heading from the text
    # underneath it, which is exactly the structure the chunker needs.
    def visit(node) -> None:
        qname = getattr(node, "qname", None)
        if qname is None:
            return
        local = qname[1]

        if local == "h":
            body = _normalize(teletype.extractText(node))
            if body:
                level = int(node.getAttribute("outlinelevel") or 1)
                blocks.append(Block(text=body, level=min(max(level, 1), 6)))
            return

        if local == "p":
            body = _normalize(teletype.extractText(node))
            if body:
                blocks.append(Block(text=body, level=0))
            return

        if local == "table":
            rows = []
            for row in node.getElementsByType(odf_table.TableRow):
                cells = [
                    teletype.extractText(c).strip()
                    for c in row.getElementsByType(odf_table.TableCell)
                ]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append(Block(text="\n".join(rows), level=0))
            return

        for child in getattr(node, "childNodes", []):
            visit(child)

    for child in document.text.childNodes:
        visit(child)

    if not blocks:
        raise ParseError("No text found in OpenDocument file")
    return ParsedDocument(blocks=blocks)


# --------------------------------------------------------------------------- legacy


def parse_rtf(path: Path) -> ParsedDocument:
    try:
        from striprtf.striprtf import rtf_to_text

        text = rtf_to_text(path.read_text(encoding="latin-1", errors="ignore"))
        if text.strip():
            return ParsedDocument(blocks=_blocks_from_markdown(_normalize(text)))
    except Exception as exc:
        log.warning("striprtf failed for %s (%s); trying LibreOffice", path.name, exc)
    return parse_via_libreoffice(path)


def parse_via_libreoffice(path: Path) -> ParsedDocument:
    """Convert legacy formats to docx with headless LibreOffice, then reuse the docx path."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise ParseError(
            f"Reading {path.suffix} files requires LibreOffice, which is not installed. "
            "Convert the file to .docx or .pdf and re-upload, or run the app via Docker "
            "where LibreOffice is included."
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "docx", "--outdir", tmpdir, str(path)],
                check=True,
                capture_output=True,
                timeout=180,
            )
        except subprocess.TimeoutExpired as exc:
            raise ParseError("LibreOffice conversion timed out") from exc
        except subprocess.CalledProcessError as exc:
            raise ParseError(
                f"LibreOffice conversion failed: {exc.stderr.decode(errors='ignore')[:300]}"
            ) from exc

        converted = list(Path(tmpdir).glob("*.docx"))
        if not converted:
            raise ParseError("LibreOffice produced no output file")
        return parse_docx(converted[0])


# --------------------------------------------------------------------------- dispatch

_PARSERS = {
    "text/plain": parse_text,
    "text/markdown": parse_text,
    "application/pdf": parse_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": parse_docx,
    "application/vnd.oasis.opendocument.text": parse_odf,
    "application/vnd.oasis.opendocument.presentation": parse_odf,
    "application/vnd.oasis.opendocument.spreadsheet": parse_odf,
    "application/rtf": parse_rtf,
    "text/rtf": parse_rtf,
    "application/msword": parse_via_libreoffice,
    "image/png": parse_image,
    "image/jpeg": parse_image,
    "image/webp": parse_image,
}


def parse_document(path: Path, mime_type: str) -> ParsedDocument:
    parser = _PARSERS.get(mime_type)
    if parser is None:
        raise UnsupportedFormat(f"No parser for MIME type {mime_type!r}")
    doc = parser(path)
    if not doc.blocks and not doc.warnings:
        raise ParseError("Document contained no readable text")
    return doc


def parse_plaintext(text: str) -> ParsedDocument:
    return ParsedDocument(blocks=_blocks_from_markdown(_normalize(text)))
