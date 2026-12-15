"""Reproducible paired PDF fixtures for evidence retrieval, scope and unit tests.

The offline reader recognizes the literal fixture format. It has no access to
gold labels, document paths or hidden pages. Use --live for a configured LLM.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anchordoc import CachedLLM, DocumentSet, estimate_tokens  # noqa: E402
from benchmarks.run_adversarial_verify import write_text_pdf  # noqa: E402


RULE = "Provide a quality certificate."
UPDATE = "Provide a quality certificate and a signed acceptance record."
CERT = "Quality certificate issued to Acme Ltd for AX-1 in FY2025."
RECEIPT = "Signed handover receipt issued to Acme Ltd for AX-1 in FY2025."
PROMISE = "Acme Ltd confirms compliance with the signed acceptance record requirement for AX-1 in FY2025."
REJECT = "Handover explicitly refused for Acme Ltd for AX-1 in FY2025."
SCOPE = {"entity": "Acme Ltd", "period": "FY2025", "product": "AX-1"}


class FixtureReader:
    """Extract literal fixture lines only. Leave attribution and scope to AnchorDoc."""

    def chat_json(self, purpose, system, user, **kwargs):
        assert purpose == "anchordoc_compliance_facts"
        plan = json.loads(user.split("Checks: ", 1)[1].splitlines()[0])
        lines = user.split("Candidate Evidence Pages:\n")[-1].splitlines()
        rows = []
        for check in plan:
            cert = "certificate" in check["requirement"].lower()
            prefixes = ("Quality certificate issued",) if cert else ("Signed handover", "Handover explicitly")
            quote = next((s for s in lines if s.startswith(prefixes)), "")
            kind = "material" if quote else "none"
            if not quote and not cert and PROMISE in lines:
                quote, kind = PROMISE, "response"
            rows.append(
                dict(
                    id=check["id"],
                    verbatim_quote=quote,
                    offer_kind=kind,
                    covered=bool(quote),
                    against=quote.startswith("Handover explicitly"),
                )
            )
        return {"checks": rows}, ""


def fixture(directory: Path, variant: str) -> tuple[Path, str]:
    directory.mkdir(parents=True, exist_ok=True)
    original = {
        "document": "rules",
        "page": 1,
        "quote": RULE,
        "constraints": SCOPE,
        "checks": [{"requirement": "Quality certificate", "material_required": True}],
    }
    amendment = {
        "document": "change",
        "page": 1,
        "replaces": "rules",
        "quote": UPDATE,
        "constraints": SCOPE,
        "checks": [
            *original["checks"],
            {
                "requirement": "Signed acceptance record",
                "material_required": True,
                "search_terms": ["handover receipt"],
            },
        ],
    }
    item = {"id": "delivery", "title": "Delivery", "source": original, "amendments": [amendment]}
    proof = RECEIPT
    expected = "pass"
    if variant in ("original", "missing"):
        proof = "End of file."
        if variant == "original":
            item["amendments"] = []
        else:
            expected = "needs_review"
    elif variant in ("company", "year", "product"):
        before, after = {
            "company": ("Acme Ltd", "Other Ltd"),
            "year": ("FY2025", "FY2024"),
            "product": ("AX-1", "AX-10"),
        }[variant]
        proof, expected = RECEIPT.replace(before, after), "needs_review"
    elif variant == "contradiction":
        proof, expected = REJECT, "fail"
    elif variant == "response":
        proof, expected = PROMISE, "needs_review"
    docs = {
        "rules": ("rule", [[RULE, RECEIPT]]),
        "change": ("amendment", [[UPDATE]]),
        "submission": ("evidence", [[CERT, PROMISE]]),
        "exhibits": (
            "evidence",
            [["Shipping schedule"]] * (799 if variant == "tail" else 0)
            + [[proof], ["General terms and catalog"], ["Illustrative warranty schedule"]],
        ),
    }
    entries = []
    for key, (role, pages) in docs.items():
        path = write_text_pdf(directory / f"{key}.pdf", pages)
        entries.append(dict(id=key, path=path.name, role=role))
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps(dict(documents=entries, items=[item]), indent=2), encoding="utf-8")
    return manifest, expected


PAIRS = {
    "evidence": ("complete", "missing"),
    "entity": ("complete", "company"),
    "period": ("complete", "year"),
    "product": ("complete", "product"),
    "proof_type": ("complete", "response"),
    "replacement": ("original", "missing"),
    "explicit_conflict": ("complete", "contradiction"),
    "distance": ("complete", "tail"),
}
MODES = {
    "initial": dict(top_k=1, max_rounds=0),
    "top_3": dict(top_k=3, max_rounds=0),
    "followup": dict(top_k=1, max_rounds=1, max_extra_pages=2),
    "full_text": dict(read_all=True, max_rounds=0),
}


def run(out: Path, live: bool = False, *, bounded_only: bool = False) -> dict:
    modes = {k: v for k, v in MODES.items() if not bounded_only or k != "full_text"}
    cases = list(dict.fromkeys(v for pair in PAIRS.values() for v in pair))
    rows = []
    llm = CachedLLM(cache_dir=out / "cache") if live else FixtureReader()
    for name in cases:
        manifest, expected = fixture(out / name, name)
        data = json.loads(manifest.read_text())
        item = data["items"][0]
        for mode, params in modes.items():
            if live:
                llm.reset_stats()
            start = time.perf_counter()
            docs = DocumentSet.load(manifest.parent, data["documents"])
            verdict = docs.audit(item, llm, **params)
            elapsed = time.perf_counter() - start
            refs = verdict["read"]
            tokens = sum(estimate_tokens(docs.documents[p["document"]].page_text(p["page"])) for p in refs)
            rows.append(
                dict(
                    case=name,
                    mode=mode,
                    expected=expected,
                    actual=verdict["status"],
                    pages=len(refs),
                    evidence_text_token_estimate=tokens,
                    seconds=round(elapsed, 4),
                    usage=llm.snapshot_stats() if live else {},
                    result=verdict,
                )
            )
    summary = {}
    for mode in modes:
        selected = [r for r in rows if r["mode"] == mode]
        ok = {r["case"] for r in selected if r["actual"] == r["expected"]}
        summary[mode] = dict(
            correct=len(ok),
            cases=len(selected),
            paired_correct=sum(a in ok and b in ok for a, b in PAIRS.values()),
            pairs=len(PAIRS),
            false_pass=sum(r["expected"] != "pass" and r["actual"] == "pass" for r in selected),
            missed_pass=sum(r["expected"] == "pass" and r["actual"] != "pass" for r in selected),
            pages=sum(r["pages"] for r in selected),
            evidence_text_token_estimate=sum(r["evidence_text_token_estimate"] for r in selected),
            seconds=round(sum(r["seconds"] for r in selected), 4),
        )
    report = dict(
        reader=llm.model if live else "literal fixture reader", pairs=PAIRS, summary=summary, rows=rows
    )
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Use the configured provider on synthetic files.")
    parser.add_argument("--bounded-only", action="store_true", help="Skip the 800-page full context trial.")
    args = parser.parse_args()
    print(json.dumps(run(args.out, args.live, bounded_only=args.bounded_only)["summary"], indent=2))
