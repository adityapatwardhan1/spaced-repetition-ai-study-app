"""Builders for the binary parser fixtures (docx, odt, pdf).

The document content lives here rather than in committed binaries so the fixture
inputs stay reviewable in a diff. The expected parse output is what is committed,
as golden JSON under tests/golden/.
"""

from pathlib import Path

from tests._pdfgen import write_pdf

# (level, text): level 0 is body copy, 1-6 are heading levels.
DOCX_CONTENT: list[tuple[int, str]] = [
    (1, "Probability Refresher"),
    (0, "A random variable assigns a number to every outcome of an experiment."),
    (2, "Bayes Rule"),
    (0, "Bayes rule turns a prior belief into a posterior belief using a likelihood."),
    (0, "The denominator is the marginal likelihood, which normalizes the result."),
    (2, "Expectation"),
    (0, "The expectation of a random variable is its probability weighted average."),
]

ODT_CONTENT: list[tuple[int, str]] = [
    (1, "Linear Algebra Notes"),
    (0, "A matrix is a rectangular array of numbers representing a linear map."),
    (2, "Eigenvectors"),
    (0, "An eigenvector keeps its direction under a linear map and is only rescaled."),
    (0, "The scaling factor is the corresponding eigenvalue."),
]

PDF_PAGES: list[list[str]] = [
    [
        "CHAPTER 1 OPTIMIZATION",
        "Gradient descent minimizes a loss function by taking steps",
        "proportional to the negative gradient.",
    ],
    [
        "1.1 Learning Rate",
        "The learning rate sets the step size. Too large and the",
        "iteration diverges, too small and it crawls.",
    ],
]


def build_docx(path: Path) -> Path:
    import docx

    document = docx.Document()
    for level, text in DOCX_CONTENT:
        if level:
            document.add_heading(text, level=level)
        else:
            document.add_paragraph(text)

    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Symbol"
    table.cell(0, 1).text = "Meaning"
    table.cell(1, 0).text = "E[X]"
    table.cell(1, 1).text = "expected value"

    document.save(str(path))
    return path


def build_odt(path: Path) -> Path:
    from odf.opendocument import OpenDocumentText
    from odf.text import H, P

    document = OpenDocumentText()
    for level, text in ODT_CONTENT:
        if level:
            document.text.addElement(H(outlinelevel=level, text=text))
        else:
            document.text.addElement(P(text=text))
    document.save(str(path))
    return path


def build_pdf(path: Path) -> Path:
    return write_pdf(path, PDF_PAGES)


def build_scanned_pdf(path: Path) -> Path:
    """Pages with no extractable text, as an image-only scan would produce."""
    return write_pdf(path, [[], [], ["4"]])
