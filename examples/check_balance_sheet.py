"""Generate the browser's evidence records and optionally test a local reader."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from itertools import product
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from anchordoc import DocContext, parse_page_rows  # noqa: E402

URL = "https://www.apple.com/newsroom/pdfs/fy2024-q4/FY24_Q4_Consolidated_Financial_Statements.pdf"
SHA = "af9646018330484238d357f1168ae74194fd768f4ea9921e4b2828c88309320c"
LABELS = {"assets": "Total current assets", "stock": "Inventories"}
YEARS = ["2024", "2023"]
MODEL = "qwen2.5:1.5b"
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 140}


def verify(ctx, year, assets, stock, total):
    return ctx.verify(
        operands=[
            dict(name=name, row_label=label, page=2, period=year, unit="million", value=value)
            for (name, label), value in zip(LABELS.items(), [assets, stock])
        ],
        formula="assets - stock", claimed_value=total, claimed_unit="million",
    )


def build(ctx):
    """Keep only fixed-case evidence. The browser compares the entered integer total."""
    rows = parse_page_rows(2, ctx.doc.page_text(2))
    cells = {}
    for name, label in LABELS.items():
        row, = [r for r in rows if r.raw_line.startswith(label + " ")]
        if row.periods != YEARS or len(row.values) != 2:
            raise ValueError(f"Cannot bind the two source cells for {label}")
        cells[name] = {y: int(v[0]) for y, v in zip(YEARS, row.values)}

    records = {}
    for year, assets_year, stock_year in product(YEARS, repeat=3):
        a, b = cells["assets"][assets_year], cells["stock"][stock_year]
        report = verify(ctx, year, a, b, a - b)
        expected = year == assets_year == stock_year
        if report["verified"] != expected:
            raise ValueError(report["diagnostics"])
        if expected and verify(ctx, year, a, b, a - b + 1)["verified"]:
            raise ValueError("Unexpected acceptance of an incorrect total")
        if not expected and "PERIOD_MISMATCH" not in report["error_codes"]:
            raise ValueError("Missing year mismatch")
        records[f"{year}/{a}/{b}"] = {
            "verdict": report["verdict"],
            "errors": report["error_codes"],
            "result": report["calc_value"] if expected else None,
            "anchors": [op["line_anchor"] for op in report["operands"]],
            "matched": [op["verified"] for op in report["operands"]],
        }
    return dict(source=URL, sha256=SHA, page=2, cells=cells, checks=records)


def reader(ctx):
    """Fixed prompt for both years, no expected figures in the instructions."""
    port = int(os.environ.get("OLLAMA_PORT", "11434"))
    prompt = (
        "Use only page 2 below. For {year}, what were Apple's total current assets "
        "excluding inventories, in millions of USD? Copy total current assets and "
        "inventories separately, then subtract inventories. Return JSON only with "
        "keys assets, stock and total (integer values, no commas).\n\n"
    )
    out = []
    for year in YEARS:
        payload = dict(model=MODEL, options=OPTIONS, stream=False, format="json",
                       messages=[{"role": "user", "content": prompt.format(year=year)
                                  + ctx.doc.page_text(2)}])
        req = Request(f"http://127.0.0.1:{port}/api/chat", json.dumps(payload).encode(),
                      {"Content-Type": "application/json"})
        with urlopen(req, timeout=180) as response:
            raw = json.load(response)["message"]["content"]
        row = {"year": year, "response": raw, "verdict": "UNPARSEABLE"}
        try:
            values = json.loads(raw)
            if all(type(values[k]) is int for k in ("assets", "stock", "total")):
                result = verify(ctx, year, values["assets"], values["stock"], values["total"])
                row.update(verdict=result["verdict"], errors=result["error_codes"])
        except (ValueError, KeyError, TypeError):
            pass
        out.append(row)
    return dict(sha256=SHA, model=MODEL, options=OPTIONS, prompt=prompt, runs=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--ollama", action="store_true", help="Run two local model calls")
    args = parser.parse_args()
    if hashlib.sha256(args.pdf.read_bytes()).hexdigest() != SHA:
        parser.error("Expected the pinned Apple Q4 FY2024 PDF. Review any new revision first.")
    context = DocContext.open(args.pdf)
    print(json.dumps(reader(context) if args.ollama else build(context), indent=2))
