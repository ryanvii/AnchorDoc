"""Optional local round-trip check. Never send a document to a cloud renderer.

Anchor matching adapted from ExactDoc refine._align (Apache-2.0,
Copyright 2026 Ebin Babu Thomas). Modified for reflowed blocks, composite
figures and confidence diagnostics. See THIRD_PARTY.
"""

import bisect
import io
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt


def _norm(value):
    return "".join(ch for ch in unicodedata.normalize("NFKC", value) if ch.isalnum()).casefold()


def _numbers(text):
    return Counter(re.findall(r"[(（]?[+\-−]?\d+(?:[.,]\d+)*[%％]?[)）]?", text))


def _chain(positions):
    # Longest increasing chain of unambiguous anchors, ignoring reflowed page breaks.
    tails = []
    for position in positions:
        index = bisect.bisect_left(tails, position)
        if index == len(tails):
            tails.append(position)
        else:
            tails[index] = position
    return len(tails)


def _probes(model):
    probes = []
    for block in model["blocks"]:
        for cell in block.get("cells", [block]):
            value = _norm(cell["text"])
            if len(value) >= 14:
                probes.append(value[:24])
    counts = Counter(probes)
    return [a for a in probes if counts[a] == 1]


def _locations(probes, pages):
    # Scan once per probe length, not once per paragraph per page.
    text = "".join(pages)
    wanted = set(probes)
    locations = {}
    for width in sorted(set(map(len, probes))):
        for i in range(len(text) - width + 1):
            key = text[i : i + width]
            if key in wanted:
                locations[key] = None if key in locations else i
    return [locations[a] for a in probes if locations.get(a) is not None]


def measure(path, model, expected_numbers):
    import pymupdf

    pages = []
    amounts = Counter()
    captions = Counter(
        _norm(block["text"])[:18] for block in model["blocks"] if block.get("layout") == "caption"
    )
    nearby = Counter()
    clipped = 0
    blank = 0
    with pymupdf.open(path) as rendered:
        for page in rendered:
            raw = page.get_text()
            pages.append(_norm(raw))
            amounts.update(_numbers(raw))
            images = page.get_image_info()
            blank += int(not raw.strip() and not images and not page.get_drawings())
            for im in images:
                x, t, r, b = im["bbox"]
                clipped += int(x < -1 or t < -1 or r > page.rect.width + 1 or b > page.rect.height + 1)
                band = pymupdf.Rect(0, b - 1, page.rect.width, b + 36)
                if b < page.rect.height:
                    nearby[_norm(page.get_textbox(band))[:18]] += 1
    probes = _probes(model)
    positions = _locations(probes, pages)
    return dict(
        pages=len(pages),
        blank_pages=blank,
        overflow=max(0, len(pages) - model["pages"]),
        probes=len(probes),
        missing_or_ambiguous=len(probes) - len(positions),
        order_breaks=len(positions) - _chain(positions),
        numeric_differences=sum((expected_numbers - amounts).values())
        + sum((amounts - expected_numbers).values()),
        detached_captions=sum((captions - nearby).values()),
        clipped_images=clipped,
    )


def _render(binary, doc, folder, name):
    word = folder / (name + ".docx")
    doc.save(word)
    subprocess.run(
        [
            binary,
            "-env:UserInstallation=" + (folder / "profile").as_uri(),
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(folder),
            str(word),
        ],
        cwd=folder,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=90,
        check=True,
    )
    return word.with_suffix(".pdf")


def _compact(doc):
    # Keep text, numbering, anchors and type sizes intact.
    stream = io.BytesIO()
    doc.save(stream)
    result = Document(stream)
    for p in result.paragraphs:
        fmt = p.paragraph_format
        fmt.space_after = Pt(2)
        fmt.space_before = Pt(3 if p.style.name.startswith("Heading") else 0)
        fmt.line_spacing = 1.0
    for table in result.tables:
        for side in ("top", "bottom"):
            for item in table._tbl.xpath("w:tblPr/w:tblCellMar/w:" + side):
                item.set(qn("w:w"), "18")
    return result


def _dominates(new, old):
    keys = (
        "overflow",
        "blank_pages",
        "numeric_differences",
        "missing_or_ambiguous",
        "detached_captions",
        "clipped_images",
        "order_breaks",
    )
    return all(new[k] <= old[k] for k in keys) and any(new[k] < old[k] for k in keys)


def check(doc, model):
    binary = os.environ.get("SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice")
    if not binary:
        raise RuntimeError("Local LibreOffice required for --verify. Set SOFFICE to its executable.")
    text = "\n".join(
        "".join(t.text or "" for t in p.iter(qn("w:t"))) for p in doc.element.body.iter(qn("w:p"))
    )
    expected = _numbers(text)
    report = dict(renderer="LibreOffice", selected="original")
    with tempfile.TemporaryDirectory(prefix="anchordoc-check-") as folder:
        root = Path(folder).resolve()
        try:
            initial = measure(_render(binary, doc, root, "original"), model, expected)
            report["original"] = initial
            if initial["overflow"] or initial["detached_captions"] or initial["clipped_images"]:
                candidate = _compact(doc)
                trial = measure(_render(binary, candidate, root, "compact"), model, expected)
                report["compact"] = trial
                if _dominates(trial, initial):
                    report["selected"] = "compact"
                    doc = candidate
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
            raise RuntimeError(f"Local DOCX rendering failed ({type(exc).__name__})") from exc
    return doc, report
