"""Minimal text-PDF writer for parser fixtures.

Generating fixture PDFs at test time keeps binaries out of the repo while still
giving the parser real PDF bytes to chew on. Only what pypdf needs to extract
text: one Helvetica font, one content stream per page.
"""

from pathlib import Path


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _content_stream(lines: list[str]) -> bytes:
    body = ["BT", "/F1 12 Tf", "14 TL", "72 720 Td"]
    for index, line in enumerate(lines):
        if index:
            body.append("T*")
        body.append(f"({_escape(line)}) Tj")
    body.append("ET")
    return "\n".join(body).encode("latin-1")


def write_pdf(path: Path, pages: list[list[str]]) -> Path:
    """Write a PDF where each page renders one list of text lines."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # object numbers are 1-based

    font_num = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    # The pages object needs its own number before the page objects can point at it.
    pages_num = len(objects) + 1
    objects.append(b"")  # placeholder, filled in once kids are known

    kids: list[int] = []
    for lines in pages:
        stream = _content_stream(lines)
        contents_num = add(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
        kids.append(
            add(
                b"<< /Type /Page /Parent "
                + str(pages_num).encode()
                + b" 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 "
                + str(font_num).encode()
                + b" 0 R >> >> /Contents "
                + str(contents_num).encode()
                + b" 0 R >>"
            )
        )

    kid_refs = b" ".join(f"{n} 0 R".encode() for n in kids)
    objects[pages_num - 1] = (
        b"<< /Type /Pages /Kids [" + kid_refs + b"] /Count " + str(len(kids)).encode() + b" >>"
    )
    catalog_num = add(b"<< /Type /Catalog /Pages " + str(pages_num).encode() + b" 0 R >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n"

    xref_at = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size "
        + str(len(objects) + 1).encode()
        + b" /Root "
        + str(catalog_num).encode()
        + b" 0 R >>\nstartxref\n"
        + str(xref_at).encode()
        + b"\n%%EOF\n"
    )

    path.write_bytes(bytes(out))
    return path
