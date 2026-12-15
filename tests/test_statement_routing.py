"""Offline checks for document selection, page budgets and reader grading."""

import pytest

from anchordoc import DocumentSet, PdfDocument
from anchordoc.retrieve.statements import route_filings
from benchmarks.run_reader_comparison import score

NUMBERS = "\nFY2025 FY2024\n110 100\n85 72\n42 39\n27 26"
FILING = [
    "Aster operating income cash flow assets balance sheet " * 12,
    "Consolidated Statements of Operations\nRevenue\nOperating income\nNet income" + NUMBERS,
    "Consolidated Balance Sheets\nProperty, plant\nTotal assets\nReceivables" + NUMBERS,
    "Consolidated Balance Sheets (continued)\nTotal liabilities" + NUMBERS,
    "Consolidated Statements of Cash Flows\nInvesting activities\nFinancing activities" + NUMBERS,
    "Notes to the consolidated statements of operations\nRevenue" + NUMBERS,
]


def test_rank_complementary_pages_before_continuations():
    docs = {
        key: PdfDocument.from_pages(FILING)
        for key in ("Aster", "Aster_2024_10K", "Boreal_2025", "Aster_2025_10K")
    }
    roles = {key: "evidence" for key in docs}
    roles["Aster"] = "rule"
    corpus = DocumentSet(docs, roles)
    q = "Aster FY2025 operating income, assets and cash flows"
    assert corpus.search(q, 4) == [{"document": "Aster_2025_10K", "page": p} for p in [2, 3, 5, 4]]
    assert corpus.search(q, 2) == corpus.search(q, 4)[:2]
    assert corpus.search("Aster FY2025 assets", 2)[1]["page"] == 4
    with pytest.raises(ValueError):
        corpus.search(q, False)
    with pytest.raises(ValueError):
        corpus.search("   ")


def test_no_financial_signals_keep_lexical_hits():
    from anchordoc.retrieve.statements import needs

    assert not needs("road repair and property tax")
    docs = {
        "exhibit": PdfDocument.from_pages(["Shipping certificate", "Blue seal"]),
        "change": PdfDocument.from_pages(FILING),
    }
    corpus = DocumentSet(docs, {"exhibit": "evidence", "change": "amendment"})
    assert corpus.search("shipping") == corpus.search("shipping", mode="collection")
    assert corpus.search("operating income") == []


def test_period_and_issuer_routing():
    keys = ["Aster_2025_10K", "Other_2025Q2", "Aster_2025Q2_EARNINGS", "Aster_2024Q2_EARNINGS"]
    assert route_filings(keys, "Aster FY2025 revenue") == [keys[0]]
    assert route_filings(keys, "Q2 2025 Aster earnings release") == [keys[2]]
    assert route_filings(keys, "Another firm FY2025") == []
    for short in ("A&B", "AnB", "ANB", "AB"):
        assert route_filings(["Alpha_Beta_2024"], f"{short} FY2024") == ["Alpha_Beta_2024"]
    assert route_filings(["Atlantic_Basin_Co_2024", "Basin_2024"], "ABC FY2024") == ["Atlantic_Basin_Co_2024"]


def test_reader_requires_explicit_null_and_separates_citations():
    assert score('{"answer":null}', None, []) == {"correct": True, "exact_pages": None}
    for invalid in ("{}", '{"answer": null} {"answer": 42}', '{"answer": "null"}', "no answer"):
        assert not score(invalid, None, [])["correct"]
    assert not score('{"answer":true}', 1, [])["correct"]
    assert score('{"answer":85,"pages":["A:2","B:2"]}', 85, ["A:2", "A:4"]) == {
        "correct": True,
        "exact_pages": False,
    }
    assert score('{"answer":180,"pages":["A:4","A:2"]}', 85, ["A:2", "A:4"]) == {
        "correct": False,
        "exact_pages": True,
    }


@pytest.mark.parametrize("method", ["auto", "collection", "bge", "full", "pageindex"])
def test_reader_comparison_rejects_non_local_server(method, tmp_path):
    from benchmarks.run_reader_comparison import run

    with pytest.raises(ValueError, match="local"):
        run(tmp_path, "https://example.invalid/v1", "example", method)


def test_recheck_wrong_values_and_changed_inputs(tmp_path):
    import hashlib
    import json

    from benchmarks.recheck_reader import replay
    from benchmarks.run_reader_comparison import filings

    pdfs = filings(tmp_path)
    report = {
        "files": {k: {"sha256": hashlib.sha256(v.read_bytes()).hexdigest()} for k, v in pdfs.items()},
        "results": [
            {"id": "capex", "raw": '{"answer":180}'},
            {"id": "adjusted", "raw": '{"answer":4}'},
            {"id": "capex", "raw": '{"answer":85}'},
            {"id": "adjusted", "raw": '{"answer":-5}'},
            {"id": "adjusted", "raw": '{"answer":null}'},
        ],
    }
    path = tmp_path / "reader.json"
    path.write_text(json.dumps(report))
    results = replay(path)
    assert [r["calc_value"] for r in results[:2]] == [85, -5]
    assert all("FORMULA_MISMATCH" in r["error_codes"] and not r["verified"] for r in results[:2])
    assert all(r["verified"] for r in results[2:4])
    assert results[4]["abstained"]
    pdfs["notes"].write_bytes(pdfs["partial"].read_bytes())
    with pytest.raises(ValueError, match="changed"):
        replay(path)
