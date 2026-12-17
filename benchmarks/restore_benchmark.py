"""Local, matched-source conversion comparison. See docs/restore-experiment.md."""

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf
from docx import Document
from docx.oxml.ns import qn

if __package__:
    from .check_restore import norm, windows
else:
    from check_restore import norm, windows

DATA = Path(__file__).with_name("restore")
ENGINES = ("old", "pdf2docx", "healer", "exact-lo", "final")
SPLITS = ("dev", "hold", "target")


def cases():
    return [json.loads(line) for line in (DATA / "cases.jsonl").read_text().splitlines()]


def labels():
    result = defaultdict(list)
    for line in (DATA / "rows.tsv").read_text(encoding="utf-8").splitlines():
        name, *row = line.split("\t")
        result[name].append(row)
    return result


def prepare(root, source):
    """Match by SHA-256. Never copy input paths or whole documents into the manifest."""
    paths = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in source.rglob("*.pdf")}
    missing = [c["id"] for c in cases() if c["sha"] not in paths]
    if missing:
        raise ValueError(f"Missing PDFs: {missing}")
    for split in SPLITS:
        (root / split).mkdir(parents=True, exist_ok=False, mode=0o700)
    for c in cases():
        with pymupdf.open(paths[c["sha"]]) as pdf:
            with pymupdf.open() as excerpt:
                for n in c["pages"]:
                    excerpt.insert_pdf(pdf, from_page=n - 1, to_page=n - 1)
                excerpt.save(root / c["split"] / (c["id"] + ".pdf"), garbage=3, deflate=True)
            if "challenge" in c:
                for name in labels():
                    if name.startswith(c["challenge"]):
                        i = int(name.removeprefix(c["challenge"])) - 1
                        with pymupdf.open() as page:
                            page.insert_pdf(pdf, from_page=i, to_page=i)
                            page.save(root / "target" / (name + ".pdf"))


def convert(tag, src, dest):
    word = str(dest / "restored.docx")
    if tag == "pdf2docx":
        from pdf2docx import Converter

        converter = Converter(str(src))
        try:
            converter.convert(word)
        finally:
            converter.close()
    elif tag == "healer":
        from docx_healer import heal, HealerConfig

        heal(str(src), word, config=HealerConfig(mode="editable"))
    elif tag == "exact-lo":
        from exactdoc import convert as exact

        exact(str(src), word)
    else:
        from anchordoc.restore.engine import convert_pdf_to_docx

        convert_pdf_to_docx(str(src), word, report_path=str(dest / "report.json"))
    Document(word)


def run(root, engine, python):
    # Use an isolated interpreter per version. Run outside this checkout so
    # an installed old version cannot be shadowed by our working tree.
    for split in SPLITS:
        for src in sorted((root / split).glob("*.pdf")):
            dest = root / (split + "-runs") / engine / src.stem
            dest.mkdir(mode=0o700, parents=True, exist_ok=False)
            with (dest / "log").open("w") as log:
                try:
                    code = subprocess.run(
                        [python, __file__, str(root), "worker", engine, str(src), str(dest)],
                        cwd=root,
                        stdout=log,
                        stderr=log,
                        timeout=45,
                    ).returncode
                except subprocess.TimeoutExpired:
                    code = 124
            (dest / "status.json").write_text(json.dumps({"code": code}))


def compact(s):
    return "".join(s.split())


def financial(doc, name, expected):
    """Strict cells, and a secondary metric allowing separate currency/empty columns."""
    years = None
    if not name.startswith("d") and name not in ("AMAZON41", "NETFLIX46"):
        years = ["2017", "2018", "2019"] if name.startswith("AMAZON") else ["2017", "2016", "2015"]
        if name == "AMAZON40":
            years = years[1:]
        if name == "NETFLIX45":
            years = years[:2]
    strict = set()
    flexible = set()
    dated = set()
    for table in doc.tables:
        header = False
        for row in table.rows:
            cells = [compact(c.text) for c in row.cells]
            if years and cells == ["", *years]:
                header = True
            if cells:
                cells[0] = cells[0].rstrip(".")
            simplified = []
            for cell in cells:
                if not cell:
                    continue
                if simplified and simplified[-1] == "$":
                    simplified[-1] += cell
                else:
                    simplified.append(cell)
            for i, truth in enumerate(expected):
                wanted = [compact(s) for s in truth]
                if cells == wanted:
                    strict.add(i)
                    if header:
                        dated.add(i)
                if simplified == wanted:
                    flexible.add(i)
    return dict(strict=len(strict), flexible=len(flexible), dated=len(dated))


def evaluate(root, split, name, expected):
    source = Counter()
    with pymupdf.open(root / split / (name + ".pdf")) as pdf:
        for page in pdf:
            for line in page.get_text().splitlines():
                source.update(windows(norm(line)))
    result = {}
    for engine in ENGINES:
        folder = root / (split + "-runs") / engine / name
        code = json.loads((folder / "status.json").read_text())["code"]
        result[engine] = {"code": code}
        if code:
            continue
        doc = Document(folder / "restored.docx")
        body = doc.element.body
        text = "".join(el.text or "" for el in body.iter(qn("w:t")))
        result[engine].update(tables=len(doc.tables), matched=sum((windows(norm(text)) & source).values()))
        if expected:
            result[engine].update(financial(doc, name, expected))
    return dict(id=name, split=split, source=sum(source.values()), runs=result)


def score(root, output):
    expected = labels()
    with output.open("x") as out:
        for split in SPLITS:
            ids = (
                [c["id"] for c in cases() if c["split"] == split]
                if split != "target"
                else sorted(n for n in expected if not n.startswith("d"))
            )
            rows = [evaluate(root, split, n, expected.get(n)) for n in ids]
            for r in rows:
                print(json.dumps(r, separators=(",", ":")), file=out)
            common = [r for r in rows if r["source"] and all(not x["code"] for x in r["runs"].values())]
            denom = sum(r["source"] for r in common)
            print(split, len(rows), "matched sample", len(common), "windows", denom)
            for engine in ENGINES:
                successes = sum(not r["runs"][engine]["code"] for r in rows)
                stats = Counter()
                for r in common:
                    stats.update(r["runs"][engine])
                percent = 100 * stats["matched"] / denom if denom else 0
                print(engine, successes, f"{percent:.3f}%", dict(stats))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("prepare").add_argument("corpus", type=Path)
    runner = sub.add_parser("run")
    runner.add_argument("engine", choices=ENGINES)
    runner.add_argument("--python", default=sys.executable)
    sub.add_parser("score").add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.op == "prepare":
        prepare(root, args.corpus)
    elif args.op == "run":
        run(root, args.engine, args.python)
    else:
        score(root, args.output)


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[2] == "worker":
        convert(sys.argv[3], Path(sys.argv[4]), Path(sys.argv[5]))
    else:
        main()
