"""Replay two synthetic calculations with hand-specified operands and formulas.

The reader supplies only the claimed answer. These checks use independent pins,
even when the reader cited different pages. Never count them as reader successes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anchordoc import DocumentSet, PdfDocument  # noqa: E402


def pin(name, document, page, row, year, value):
    return dict(
        name=name, document=document, page=page, row_label=row, period=year, value=value, unit="million"
    )


CLAIMS = {
    "capex": {
        "formula": "income + capex",
        "operands": [
            pin("income", "statements", 2, "Operating Income", "FY2024", 180),
            pin("capex", "statements", 4, "Capital Expenditures", "FY2024", -95),
        ],
    },
    "adjusted": {
        "formula": "(gross24 + charge24) / revenue24 * 100 - (gross23 + charge23) / revenue23 * 100",
        "operands": [
            pin("gross24", "statements", 2, "Gross Profit", "FY2024", 480),
            pin("gross23", "statements", 2, "Gross Profit", "FY2023", 378),
            pin("revenue24", "statements", 2, "Total Revenue", "FY2024", 1200),
            pin("revenue23", "statements", 2, "Total Revenue", "FY2023", 1050),
            pin("charge24", "notes", 2, "Restructuring in Cost of Goods Sold", "FY2024", 12),
            pin("charge23", "notes", 2, "Restructuring in Cost of Goods Sold", "FY2023", 105),
        ],
    },
}


def replay(path: Path) -> list[dict]:
    report = json.loads(path.read_text(encoding="utf-8"))
    docs = {}
    for key in ("statements", "notes"):
        pdf = path.parent / f"{key}.pdf"
        if hashlib.sha256(pdf.read_bytes()).hexdigest() != report["files"][key]["sha256"]:
            raise ValueError(f"Reader input has changed: {key}")
        docs[key] = PdfDocument.from_pdf(pdf)
    corpus = DocumentSet(docs, {k: "evidence" for k in docs})
    results = []
    for row in report["results"]:
        key = row["id"]
        if key not in CLAIMS:
            continue
        value = json.loads(row["raw"])["answer"]
        if value is None:
            results.append({"id": key, "abstained": True})
            continue
        if type(value) not in (int, float):
            raise ValueError("Expected a numeric claim or explicit null")
        results.append(corpus.calculate(dict(id=key, claimed_value=value, **CLAIMS[key])))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.report), indent=2))
