"""Optional digital PDF layout reconstruction. Install AnchorDoc[restore]."""

from pathlib import Path

from ..docbase import PdfDocument


def parse_pdf(pdf_path: str | Path, *, features=None) -> dict:
    """Recover layout without writing artifacts or invoking a language model."""
    from .engine import parse_model

    return parse_model(Path(pdf_path).expanduser().resolve(), features=features)


def to_document(model: dict) -> PdfDocument:
    """Build a searchable document with original physical pages, never synthetic merged rows.

    Source ranges are for navigation. Verify quotes against the input PDF.
    """
    if model["pages"] != len(model["source"]):
        raise ValueError("Incorrect source page count")
    doc = PdfDocument.from_pages(["\n".join(span["text"] for span in page) for page in model["source"]])
    doc.sha256 = model["pdf_sha256"]
    doc.toc_bookmarks = [
        (b["level"], b["text"], b["page"])
        for b in model["blocks"]
        if b.get("level") and b.get("zone") == "heading"
    ]
    return doc


def restore_pdf(pdf_path: str | Path, output: str | Path, *, features=None, verify=False) -> dict:
    """Write a DOCX, source model and diagnostics into a new private directory."""
    from .engine import convert_pdf_to_docx

    src = Path(pdf_path).expanduser().resolve(strict=True)
    if not src.is_file():
        raise ValueError("Expected a PDF file")
    target = Path(output).expanduser()
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        return convert_pdf_to_docx(
            str(src),
            str(target / "restored.docx"),
            report_path=str(target / "report.json"),
            features=features,
            verify=verify,
        )
    except Exception:
        # Remove only our empty output directory. Never replace any user file.
        if not any(target.iterdir()):
            target.rmdir()
        raise
