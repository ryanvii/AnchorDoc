"""Same local model, questions and synthetic PDF files. Optional PageIndex SDK and BGE.

The PageIndex SDK controls its own tools, context and prompts. Its result is a
separate system comparison, not a controlled page-ranking ablation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anchordoc import DocumentSet, PdfDocument  # noqa: E402
from benchmarks.run_adversarial_verify import write_text_pdf  # noqa: E402
from examples.quickstart_verify import build_restructuring_filing_pdf  # noqa: E402

ADJUST = (
    "By how many percentage points did adjusted gross margin change from FY2023 to FY2024? "
    "Use Note 7. Add back only restructuring charges included in cost of goods sold, "
    "then compute FY2024 minus FY2023. Give a signed number."
)
CASES = [
    ("revenue", True, "What was FY2023 total revenue in millions?", 1050, [2]),
    ("capex", True, "FY2024 operating income less absolute capital expenditures, in millions?", 85, [2, 4]),
    (
        "debt",
        True,
        "How many percentage points of headroom remained in FY2024 under the debt-to-asset covenant limit?",
        10,
        [3, 5],
    ),
    ("adjusted", True, ADJUST, -5, [2, 6]),
    ("removed_note", False, ADJUST, None, []),
    ("absent", True, "What was FY2024 net income from the Australia segment in millions?", None, []),
]
FORMAT = (
    'Use only this filing. Return JSON {"answer": number or null, "pages": ["filename.pdf:page" strings]}. '
    "Use null if any required evidence is missing. Do not estimate. No units in answer."
)


def score(raw, gold, required):
    """Separate value accuracy from exact reference matching on answerable cases."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None
    parsed = parsed if isinstance(parsed, dict) else {}
    value = parsed.get("answer")
    correct = "answer" in parsed and (
        value is None if gold is None else type(value) in (int, float) and abs(value - gold) < 0.01
    )
    pages = parsed.get("pages")
    exact = None
    if required:
        exact = (
            isinstance(pages, list) and all(isinstance(p, str) for p in pages) and set(pages) == set(required)
        )
    return {"correct": correct, "exact_pages": exact}


def pageindex_client(base, model, folder):
    os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    from pageindex import PageIndexClient

    return PageIndexClient(
        index={
            "model": "openai/" + model,
            "backend": {"api_base": base, "api_key": "local"},
            "storage_path": str(folder.resolve()),
        },
        chat={"model": "openai/" + model, "backend": {"base_url": base, "api_key": "local"}},
    )


def filings(out):
    """Use the original fixture, split at the boundary between the statements and the notes."""
    master = build_restructuring_filing_pdf(out / "master.pdf", include_note7=True)
    lines = [page.splitlines() for page in PdfDocument.from_pdf(master).pages]
    return {
        "statements": write_text_pdf(out / "statements.pdf", lines[:4]),
        "notes": write_text_pdf(out / "notes.pdf", lines[4:]),
        "partial": write_text_pdf(out / "partial.pdf", lines[4:5]),
    }


def run(out, base, model, method):
    if urlparse(base).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("This comparison expects a local OpenAI-compatible server")
    out.mkdir(parents=True, exist_ok=True)
    from openai import OpenAI

    client = OpenAI(base_url=base, api_key="local", max_retries=0, timeout=240)
    sdk = pageindex_client(base, model, out / "sdk") if method == "pageindex" else None
    result = {"model": model, "method": method, "files": {}, "results": []}
    if sdk:
        result["sdk_version"] = version("pageindex")
    dest = out / f"{method}.json"
    files = filings(out)
    submitted = {}
    for key, path in files.items():
        info = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        if sdk:
            start = time.monotonic()
            submitted[key] = sdk.submit_document(str(path))["doc_id"]
            info["index_seconds"] = round(time.monotonic() - start, 3)
            print("Indexed", key, info, flush=True)
        result["files"][key] = info
    for full in [True, False]:
        names = ["statements", "notes" if full else "partial"]
        if not sdk:
            docs = {name: PdfDocument.from_pdf(files[name]) for name in names}
            if method == "bge":
                from benchmarks.dense_pages import DensePages

                index = DensePages(docs, out / "vectors")
            elif method != "full":
                index = DocumentSet(docs, {k: "evidence" for k in names})
        for name, complete, q, gold, required in CASES:
            if complete != full:
                continue
            start = time.monotonic()
            prompt = f"{FORMAT}\nQuestion: {q}"
            pages = None
            usage = None
            if sdk:
                raw = str(sdk.chat(prompt, doc_id=[submitted[k] for k in names], max_turns=8, citations=False))
            else:
                if method == "full":
                    hits = [(k, p) for k in names for p in range(1, docs[k].num_pages + 1)]
                else:
                    args = {} if method == "bge" else {"mode": method}
                    hits = [(h["document"], h["page"]) for h in index.search(q, top_k=3, **args)]
                pages = [f"{k}.pdf:{p}" for k, p in hits]
                text = "\n\n".join(
                    f"[{k}.pdf:{p}]\n{docs[k].page_text(p)}"
                    for k, p in sorted(hits, key=lambda h: (names.index(h[0]), h[1]))
                )
                res = client.chat.completions.create(
                    model=model,
                    temperature=0,
                    max_tokens=400,
                    messages=[dict(role="user", content=f"Filing:\n{text}\n\n{prompt}")],
                )
                raw = res.choices[0].message.content or ""
                usage = res.usage.model_dump() if res.usage else None
            target = [f"statements.pdf:{p}" if p <= 4 else f"notes.pdf:{p - 4}" for p in required]
            row = dict(
                id=name,
                question=q,
                gold=gold,
                required=target,
                selected=pages,
                raw=raw,
                seconds=round(time.monotonic() - start, 2),
                usage=usage,
                **score(raw, gold, target),
            )
            result["results"].append(row)
            dest.write_text(json.dumps(result, indent=2, ensure_ascii=False))
            print(name, row["correct"], pages, raw[:170], flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--base", default="http://127.0.0.1:11434/v1")
    parser.add_argument("--model", required=True)
    parser.add_argument("--method", choices=["full", "pageindex", "bge", "collection", "auto"], required=True)
    args = parser.parse_args()
    run(args.out, args.base, args.model, args.method)
