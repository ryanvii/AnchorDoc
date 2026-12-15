"""Measure cross-file page retrieval on a local FinanceBench distribution, without an LLM."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anchordoc import DocumentSet, PdfDocument  # noqa: E402


METHODS = ["bm25", "collection", "bm25_id", "cards", "auto"]


def run(data: Path, out: Path, *, dense_cache: Path | None = None, auto_only=False):
    start = time.monotonic()
    files = sorted((data / "financebench_pdfs").glob("*.pdf"))
    docs = {f.stem: PdfDocument.from_pdf(f) for f in files}
    corpus = DocumentSet(docs, {k: "evidence" for k in docs})
    methods = ["auto"] if auto_only else list(METHODS)
    if dense_cache:
        from benchmarks.dense_pages import DensePages

        dense = DensePages(docs, dense_cache)
        methods = ["bge_page"]
    rows = []
    for line in (data / "financebench_merged.jsonl").read_text(encoding="utf-8").splitlines():
        q = json.loads(line)
        name = q["doc_name"]
        gold = {ev["evidence_page_num"] + 1 for ev in q["evidence"]}
        if not gold or min(gold) < 1 or max(gold) > docs[name].num_pages:
            raise ValueError(q["financebench_id"])
        for method in methods:
            hits = (
                dense.search(q["question"]) if method == "bge_page" else corpus.search(q["question"], 5, method)
            )
            found = {r["page"] for r in hits if r["document"] == name}
            rows.append(
                dict(
                    question_id=q["financebench_id"],
                    method=method,
                    document=name,
                    gold=sorted(gold),
                    predicted=hits,
                    document_hit=bool(found),
                    hit=bool(found & gold),
                    all_gold=gold <= found,
                )
            )
    summary = {}
    for method in methods:
        selected = [r for r in rows if r["method"] == method]
        summary[method] = {
            "questions": len(selected),
            "multi_all": sum(r["all_gold"] and len(r["gold"]) > 1 for r in selected),
            "multi_total": sum(len(r["gold"]) > 1 for r in selected),
            **{k: sum(r[k] for r in selected) for k in ("document_hit", "hit", "all_gold")},
        }
    result = dict(
        summary=summary,
        files=len(files),
        pages=len(corpus.refs),
        top_k=5,
        elapsed=round(time.monotonic() - start, 2),
        rows=rows,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dense-cache", type=Path, help="Run the optional BGE baseline only.")
    group.add_argument(
        "--auto-only", action="store_true", help="Run only automatic filing and statement routing."
    )
    args = parser.parse_args()
    print(
        {
            k: v
            for k, v in run(args.data, args.out, dense_cache=args.dense_cache, auto_only=args.auto_only).items()
            if k != "rows"
        }
    )
