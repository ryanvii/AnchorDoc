"""Cross-document provenance and paired regression cases. No network or credentials."""

import json

import pytest

from anchordoc import DocumentSet, PdfDocument
from anchordoc.cli import main
from anchordoc.collection import run_manifest
from benchmarks.run_adversarial_verify import write_text_pdf
from benchmarks.run_evidence_pairs import FixtureReader, fixture, run


def test_document_pairs(tmp_path):
    data = run(tmp_path)
    rows = [r for r in data["rows"] if r["mode"] == "followup"]
    assert len(rows) == 9
    assert all(r["expected"] == r["actual"] for r in rows)
    assert data["summary"]["followup"]["paired_correct"] == len(data["pairs"])
    results = {r["case"]: r["result"] for r in rows}
    cert, receipt = results["complete"]["checks"]
    assert cert["citations"] == [{"document": "submission", "page": 1}]
    assert receipt["citations"] == [{"document": "exhibits", "page": 1}]
    assert results["tail"]["checks"][1]["citations"] == [{"document": "exhibits", "page": 800}]
    assert results["original"]["active"] == "rules"
    assert results["missing"]["active"] == "change"
    # The rule document deliberately contains the correct receipt as a decoy.
    assert results["missing"]["missing"] == ["Signed acceptance record"]
    assert all(p["document"] in {"submission", "exhibits"} for r in results.values() for p in r["read"])


@pytest.mark.parametrize("mode", ["unknown", "quote", "page", "role", "dupe", "traversal"])
def test_manifest_fails_closed(tmp_path, mode):
    path, _ = fixture(tmp_path, "complete")
    manifest = json.loads(path.read_text())
    change = manifest["items"][0]["amendments"][0]
    if mode == "unknown":
        change["replaces"] = "undocumented"
    elif mode == "quote":
        change["quote"] = "Waive all obligations."
    elif mode == "page":
        change["page"] = 2
    elif mode == "role":
        change["document"] = "submission"
    elif mode == "dupe":
        manifest["documents"].append(manifest["documents"][0])
    else:
        manifest["documents"][0]["path"] = "../secret.pdf"
    path.write_text(json.dumps(manifest))
    if mode in {"quote", "unknown"}:
        r = run_manifest(path, FixtureReader())["items"][0]
        assert r["status"] == "needs_review" and not r["read"]
    else:
        with pytest.raises(ValueError):
            run_manifest(path, FixtureReader())


def test_text_call_requires_explicit_model_and_shows_provenance(tmp_path, monkeypatch):
    path, _ = fixture(tmp_path, "complete")
    with pytest.raises(ValueError, match="model-audit"):
        main(["audit-set", str(path)])

    class Reader(FixtureReader):
        def chat_json(self, purpose, system, user, **kwargs):
            assert "[Document submission | Page 1]" in user
            assert "[Document exhibits | Page 1]" in user
            assert "[Document rules" not in user and "[Document change" not in user
            return super().chat_json(purpose, system, user, **kwargs)

    monkeypatch.setattr("anchordoc.cli.CachedLLM", lambda **kwargs: Reader())
    out = tmp_path / "audit.json"
    assert main(["audit-set", str(path), "--model-audit", "--json", str(out)]) == 0
    assert json.loads(out.read_text())["items"][0]["status"] == "pass"


def calculation_files(root):
    docs, ops = [], []
    for key, label, value in [("sales", "Revenue", 1420), ("cost", "Expenses", 920)]:
        path = write_text_pdf(
            root / f"{key}.pdf", [["(in millions)", "FY2025 FY2024", f"{label}  {value}  810"]]
        )
        docs.append({"id": key, "path": path.name, "role": "evidence"})
        ops.append(
            dict(document=key, page=1, name=key, row_label=label, period="FY2025", unit="million", value=value)
        )
    return dict(
        documents=docs,
        calculations=[dict(id="profit", operands=ops, formula="sales - cost", claimed_value=500)],
    )


@pytest.mark.parametrize("variant", ["valid", "swap", "formula", "duplicate", "year", "wrong_role"])
def test_multi_file_math_with_same_page_numbers(tmp_path, variant):
    data = calculation_files(tmp_path)
    calc = data["calculations"][0]
    a, b = calc["operands"]
    if variant == "swap":
        a["document"], b["document"] = b["document"], a["document"]
    elif variant == "formula":
        calc.update(formula="sales - 910", claimed_value=510)
    elif variant == "duplicate":
        b["name"] = a["name"]
    elif variant == "year":
        a["period"] = "FY2024"
    elif variant == "wrong_role":
        data["documents"][0]["role"] = "rule"
    path = tmp_path / "calc.json"
    path.write_text(json.dumps(data))
    if variant in {"duplicate", "wrong_role"}:
        with pytest.raises(ValueError):
            run_manifest(path)
        return
    output = tmp_path / "out.json"
    assert main(["audit-set", str(path), "--json", str(output)]) == 0
    r = json.loads(output.read_text())["calculations"][0]
    assert r["verified"] == (variant == "valid")
    if variant == "valid":
        assert r["calc_value"] == 500 and [op["document"] for op in r["operands"]] == ["sales", "cost"]
    elif variant == "year":
        assert "PERIOD_MISMATCH" in r["error_codes"]


def test_named_search_and_reference_isolation():
    docs = {
        k: PdfDocument.from_pages(["Total revenue increased this quarter."])
        for k in ("specification", "Acme_2022", "Acme_2023", "Other_2023")
    }
    roles = {k: "evidence" for k in docs}
    roles["specification"] = "rule"
    ds = DocumentSet(docs, roles)
    hits = ds.search("What was Acme revenue in FY2023?")
    assert hits[0] == {"document": "Acme_2023", "page": 1}
    assert len(hits) == 3 and all(p["document"] != "specification" for p in hits)
    with pytest.raises(ValueError):
        ds.search("revenue", 0)


def test_retrieval_scoring_requires_both_file_and_page(tmp_path):
    from benchmarks.run_collection_retrieval import run as evaluate

    files = tmp_path / "financebench_pdfs"
    files.mkdir()
    for key in ("Acme_2022", "Acme_2023"):
        write_text_pdf(files / f"{key}.pdf", [["Total revenue increased this quarter."]])
    records = [
        {
            "doc_name": "Acme_2023",
            "financebench_id": "sample",
            "question": "Acme revenue in 2023",
            "evidence": [{"evidence_page_num": 0}],
        }
    ]
    (tmp_path / "financebench_merged.jsonl").write_text(json.dumps(records[0]))
    report = evaluate(tmp_path, tmp_path / "results.json")
    assert report["summary"]["collection"]["all_gold"] == 1
    assert report["rows"][1]["predicted"][0]["document"] == "Acme_2023"
