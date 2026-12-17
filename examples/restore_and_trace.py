"""Restore the bundled filing and check two claims against its original PDF pages."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from anchordoc import DocContext
from anchordoc.restore import restore_pdf, to_document

FILING = Path(__file__).resolve().parents[1] / "benchmarks" / "numeric-spot-check" / "filing.pdf"


def run(output: Path) -> list[dict]:
    restore_pdf(FILING, output)
    model = json.loads((output / "model.json").read_text(encoding="utf-8"))
    # Read the PDF's source spans, which keep their original physical page numbers.
    ctx = DocContext.from_document(to_document(model))
    print(f"Navigate  {ctx.outline()['n_pages']} PDF pages")
    hits = ctx.locate("Total revenue", k=1)["hits"]
    if not hits:
        raise RuntimeError("Could not locate the revenue row in the sample filing.")
    page = hits[0]["p"]
    print(f"Retrieve  {hits[0]['section']}, PDF page {page}")
    print(ctx.read([page])["pages"][0]["text"])

    results = []
    # These are competing claims. The verifier determines which year each value belongs to.
    for amount in (1421, 1420):
        operand = dict(
            name="revenue",
            row_label="Total revenue",
            period="FY2025",
            unit="million",
            value=amount,
            page=page,
        )
        result = ctx.verify(operands=[operand])
        anchor = result["operands"][0].get("line_anchor")
        status = " ".join([result["verdict"], *result["error_codes"]])
        print(f"Verify    FY2025 USD {amount:,} million  {status}  {anchor}")
        results.append(result)
    print(f"Restore   {output / 'restored.docx'} | {output / 'model.json'} | {output / 'report.json'}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the DOCX and JSON files")
    run(parser.parse_args().output)
