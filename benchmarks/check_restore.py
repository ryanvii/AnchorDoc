"""Check one or more matched restoration runs locally. No source text is printed.

python -m benchmarks.check_restore inputs old general
Each output root contains <pdf-stem>/run/{model.json,report.json,*.docx}.
"""

import argparse
import hashlib
import json
import math
import unicodedata
from collections import Counter
from pathlib import Path

import pymupdf
from docx import Document
from docx.oxml.ns import qn


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s) if c.isalnum())


def windows(s, size=12):
    return Counter(s[i : i + size] for i in range(len(s) - size + 1))


def ref_valid(ref, sizes):
    page = ref.get("page", 0)
    box = ref.get("bbox", [])
    if not 1 <= page <= len(sizes) or len(box) != 4 or not all(map(math.isfinite, box)):
        return False
    x, y, r, b = box
    width, height = sizes[page - 1]
    return max(x, 0) < min(r, width) and max(y, 0) < min(b, height)


def summarize(folder, digest, source, sizes):
    if not (folder / "report.json").exists():
        return {"completed": False}
    report = json.loads((folder / "report.json").read_text())
    model = json.loads((folder / "model.json").read_text())
    (word,) = folder.glob("*.docx")
    assert report["pdf_sha256"] == model["pdf_sha256"] == digest
    assert hashlib.sha256(word.read_bytes()).hexdigest() == report["restored_sha256"]
    assert len(sizes) == model["pages"] == len(model["source"])
    root = Document(word).element.body
    written = windows(norm("".join(el.text or "" for el in root.iter(qn("w:t")))))
    cells = [c for b in model["blocks"] for c in b.get("cells", []) if c["text"].strip()]
    linked = multi = 0
    for c in cells:
        refs = [r for r in c.get("refs") or [] if not r.get("repeat")]
        linked += int(bool(refs) and all(ref_valid(r, sizes) for r in refs))
        multi += int(len({r["page"] for r in refs}) > 1)
    return dict(
        completed=True,
        matched=sum((source & written).values()),
        cells=len(cells),
        linked=linked,
        multi_page=multi,
        tables=report["tables"],
        column_pages=sum(x["kind"] == "column_order" for x in report["audit"]),
        warnings=len(report["warnings"]),
    )


def measure(pdf, roots):
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    with pymupdf.open(pdf) as doc:
        sizes = [(p.rect.width, p.rect.height) for p in doc]
        source = Counter()
        for p in doc:
            for line in p.get_text().splitlines():
                source.update(windows(norm(line)))
    return {
        "id": pdf.stem,
        "pages": len(sizes),
        "source_windows": sum(source.values()),
        "runs": {root.name: summarize(root / pdf.stem / "run", digest, source, sizes) for root in roots},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", type=Path)
    ap.add_argument("roots", nargs="+", type=Path)
    args = ap.parse_args()
    for p in sorted(args.inputs.glob("*.pdf")):
        print(json.dumps(measure(p, args.roots), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
