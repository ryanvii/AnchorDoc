"""Compare local DOCX text retention and check caption positions after rendering.

Supply PDF inputs, one or more <root>/<stem>/restored.docx trees, and
optionally <renders>/<root-name>/<stem>.pdf exported by the same viewer.
Only aggregate counts and file stems are printed, never source text.
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import pymupdf
from docx import Document
from docx.oxml.ns import qn

from .check_restore import norm, windows

_LABEL = re.compile(r"^(?:figure|fig|图)\d+", re.I)


def rendered_labels(path):
    """Diagnostic only. Check the text just below each image on the same page."""
    labels = Counter()
    with pymupdf.open(path) as pdf:
        for page in pdf:
            for image in page.get_image_info():
                _, _, _, bottom = image["bbox"]
                band = pymupdf.Rect(0, bottom - 1, page.rect.width, bottom + 30)
                label = _LABEL.match(norm(page.get_textbox(band)))
                if label:
                    labels[label[0].lower()] += 1
    return labels


def measure(source, run, rendered=None):
    word = run / "restored.docx"
    if not word.exists():
        return {"completed": False}
    root = Document(word).element.body
    written = windows(norm("".join(el.text or "" for el in root.iter(qn("w:t")))))
    result = dict(completed=True, matched=sum((source & written).values()))
    model = run / "model.json"
    if model.exists():
        data = json.loads(model.read_text())
        blocks = data["blocks"]
        labels = Counter()
        linked = 0
        for b in blocks:
            if "caption_id" not in b:
                continue
            cap = blocks[b["caption_id"]]
            assert b["kind"] == "image" and cap["layout"] == "caption" and cap["id"] == b["id"] + 1
            linked += 1
            label = _LABEL.match(norm(cap["text"]))
            if label:
                labels[label[0].lower()] += 1
        result.update(pairs=linked, image_errors=sum(a["reason"] == "image" for a in data["warnings"]))
        if rendered and rendered.is_file():
            result["nearby_labels"] = sum((labels & rendered_labels(rendered)).values())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("roots", nargs="+", type=Path)
    parser.add_argument("--renders", type=Path)
    args = parser.parse_args()
    for pdf in sorted(args.inputs.glob("*.pdf")):
        source = Counter()
        with pymupdf.open(pdf) as doc:
            pages = len(doc)
            for page in doc:
                for line in page.get_text().splitlines():
                    source.update(windows(norm(line)))
        runs = {}
        for root in args.roots:
            rendered = args.renders / root.name / pdf.name if args.renders else None
            runs[root.name] = measure(source, root / pdf.stem, rendered)
        print(json.dumps(dict(id=pdf.stem, pages=pages, source_windows=sum(source.values()), runs=runs)))


if __name__ == "__main__":
    main()
