"""Run from a checkout: python3 examples/evidence_followup.py --out /tmp/evidence

Extract text from two synthetic PDFs. A scripted reader stands in for the LLM.
Page ranking, follow-up, grounding, decisions and report rendering run for real.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anchordoc import FactAdjudicator, PdfDocument, export_html, export_json, export_markdown  # noqa: E402
from benchmarks.run_adversarial_verify import write_text_pdf  # noqa: E402

CERT = "Quality certificate QA-782 held by Acme Ltd for AX-1 in FY2025."
RECEIPT = "Signed handover receipt for Acme Ltd, AX-1, FY2025, signed by J. Lee."
RESPONSE = "Acme Ltd confirms compliance with acceptance requirements for AX-1 in FY2025."


class ScriptedReader:
    def chat_json(self, purpose, system, user, **kwargs):
        assert purpose == "anchordoc_compliance_facts"
        text = user.split("Candidate Evidence Pages:\n")[-1]
        checks = []
        for i, exhibit in enumerate((CERT, RECEIPT), 1):
            if exhibit in text:
                checks.append(dict(id=i, offer_kind="material", covered=True, verbatim_quote=exhibit))
            elif i == 2 and RESPONSE in text:
                # Simulate the model overclaiming coverage on a text-only response.
                checks.append(dict(id=i, offer_kind="response", covered=True, verbatim_quote=RESPONSE))
        return {"checks": checks}, "{}"


def run(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    item = json.loads(Path(__file__).with_name("evidence_checklist.json").read_text())["items"][0]
    for name, last in [("complete", RECEIPT), ("missing", "End of submission")]:
        path = write_text_pdf(out / f"{name}.pdf", [[CERT, RESPONSE], ["Shipping schedule"], [last]])
        doc = PdfDocument.from_pdf(path)
        verdict = FactAdjudicator(ScriptedReader()).audit_compliance_item(
            doc,
            item["id"],
            item["title"],
            item["requirement"],
            [1],
            constraints=item["constraints"],
            checks=item["checks"],
        )
        title = f"Synthetic submission ({name}) · scripted extraction"
        export_html([verdict], out / f"{name}.html", title=title, doc=doc)
        export_json([verdict], out / f"{name}.json")
        (out / f"{name}.md").write_text(export_markdown([verdict], title=title), encoding="utf-8")
        e = verdict.meta["evidence"]
        print(name, verdict.status, "read", e["read_pages"], "missing", e["missing"], e["stop_reason"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out)
