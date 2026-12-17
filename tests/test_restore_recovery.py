"""Editable structures, conservative rejection and offline verification."""

from types import SimpleNamespace

import pytest

from anchordoc.restore import parse_pdf, restore_pdf

fitz = pytest.importorskip("pymupdf")
docx = pytest.importorskip("docx")
from anchordoc.restore import flow, verification as check  # noqa: E402


def statement(tmp_path, header=True):
    source = tmp_path / "numbers.pdf"
    with fitz.open() as doc:
        p = doc.new_page(width=600, height=800)
        p.insert_text((40, 50), "Annual summary of revenue and costs")
        if header:
            for x, text in [(40, "Measure"), (350, "2023"), (460, "2024")]:
                p.insert_text((x, 100), text, fontsize=10)
        for n in range(7):
            y = 118 + n * 18
            for x, text in [
                (40, "Unit " + chr(65 + n)),
                (324, "$"),
                (350, f"1,40{n}"),
                (455, f"(2,30{n})"),
            ]:
                p.insert_text((x, y), text, fontsize=10)
        doc.save(source)
    return source


def test_grid_values_and_source(tmp_path):
    pdf = statement(tmp_path)
    model = parse_pdf(pdf)
    (table,) = [b for b in model["blocks"] if b.get("layout") == "stream_table"]
    assert model["source"] == parse_pdf(pdf, features=[])["source"]
    assert not any(b["kind"] == "table" for b in parse_pdf(pdf, features=[])["blocks"])
    value = next(c for c in table["cells"] if c["text"] == "$1,402")
    (ref,) = value["refs"]
    with fitz.open(pdf) as doc:
        assert "".join(doc[ref["page"] - 1].get_textbox(ref["bbox"]).split()) == "$1,402"
    out = tmp_path / "edit"
    report = restore_pdf(pdf, out)
    assert "verification" not in report
    word = docx.Document(out / "restored.docx")
    rows = word.tables[0].rows
    assert [c.text for c in rows[0].cells] == ["Measure", "2023", "2024"]
    assert [c.text for c in rows[3].cells] == ["Unit C", "$1,402", "(2,302)"]
    assert len(rows) == 8


def test_abstain_without_header_for_two_values(tmp_path):
    pdf = statement(tmp_path, False)
    model = parse_pdf(pdf)
    assert not any(b["kind"] == "table" for b in model["blocks"])
    assert any(a["kind"] == "stream_abstain" for a in model["audit"])
    with pytest.raises(ValueError):
        parse_pdf(pdf, features={"invalid"})


def test_three_columns_and_spanning_band():
    def run(x, y, end):
        line = SimpleNamespace(
            text="A sentence with enough letters.", x0=x, x1=end, y0=y, y1=y + 9, avg_size=9
        )
        return y, x, "line", line

    rows = [run(x, y, x + 155) for y in range(100, 220, 15) for x in (20, 215, 410)]
    rows.insert(12, run(20, 155, 565))
    gaps = flow.dynamic_gutters([t[-1] for t in rows], 600)
    assert len(gaps) == 2
    result = flow.reading_order(rows, gaps)
    assert [r[1] for r in result] == ([20] * 4 + [215] * 4 + [410] * 4) + [20] + (
        [20] * 4 + [215] * 4 + [410] * 4
    )
    assert result[0][-1]._column_band is not result[13][-1]._column_band


@pytest.mark.parametrize(
    "vocab,join",
    [("classification", True), ("classifi-cation classification", False), ("unrelated", False)],
)
def test_hyphen_requires_document_evidence(vocab, join):
    a = SimpleNamespace(text=vocab + " example of classifi-", page=1)
    b = SimpleNamespace(text="cation and analysis", page=1, _continuation=a)
    audit = []
    flow.repair_words([("line", a), ("line", b)], audit)
    assert bool(audit) is join
    assert getattr(b, "_join_word", False) is join


@pytest.mark.parametrize("amount,selected", [("1,412", "compact"), ("1,421", "original")])
def test_never_trade_digits_for_pagination(monkeypatch, amount, selected):
    monkeypatch.setenv("SOFFICE", "dummy")
    calls = []

    def render(binary, word, root, name):
        calls.append(name)
        path = root / (name + ".pdf")
        with fitz.open() as pdf:
            pdf.new_page().insert_text(
                (50, 50), "Income summary for this period " + ("1,412" if name == "original" else amount)
            )
            if name == "original":
                pdf.new_page()
            pdf.save(path)
        return path

    monkeypatch.setattr(check, "_render", render)
    doc = docx.Document()
    doc.add_paragraph("Income summary for this period 1,412")
    model = {"pages": 1, "blocks": [{"text": "Income summary for this period"}]}
    out, report = check.check(doc, model)
    assert calls == ["original", "compact"]
    assert report["selected"] == selected
    assert (out is doc) == (selected == "original")
    assert report["compact"]["missing_or_ambiguous"] == 0


def test_render_requires_local_binary(monkeypatch):
    monkeypatch.delenv("SOFFICE", raising=False)
    monkeypatch.setattr(check.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="LibreOffice"):
        check.check(docx.Document(), {})


def test_ambiguous_probes_and_order():
    assert check._locations(["abc", "xyz", "def"], ["abcxyz", "xyzd", "ef"]) == [0, 9]
    assert check._chain([0, 30, 10, 20, 50]) == 4
    assert check._numbers("(13) −25.50%") != check._numbers("13 25.50%")


def test_restore_and_trace_example(tmp_path):
    from examples.restore_and_trace import run

    output = tmp_path / "filing"
    wrong, correct = run(output)
    assert wrong["verdict"] == "FAILED"
    assert "PERIOD_MISMATCH" in wrong["error_codes"]
    assert correct["verified_scope"] == ["operands"]
    assert correct["verdict"] == "VERIFIED"
    assert wrong["operands"][0]["line_anchor"] == correct["operands"][0]["line_anchor"] == "p2:L05"
    assert docx.Document(output / "restored.docx").paragraphs


def test_ruled_tables_disable_implicit_layout_and_support_legacy_api():
    from anchordoc.restore.boundary import ruled_tables

    def current(*, use_layout=True, horizontal_strategy):
        return use_layout, horizontal_strategy

    def legacy(*, horizontal_strategy):
        return horizontal_strategy

    options = {"horizontal_strategy": "lines_strict"}
    assert ruled_tables(SimpleNamespace(find_tables=current), **options) == (False, "lines_strict")
    assert ruled_tables(SimpleNamespace(find_tables=legacy), **options) == "lines_strict"
