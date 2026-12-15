"""Regression cases from the independent PDF verifier tutorial review."""
import json

import pytest

from anchordoc import DocContext, PdfDocument, verify_claim
from anchordoc.cli import main as cli_main
from anchordoc.mcp_server import AnchorDocMCPApp
from benchmarks.run_adversarial_verify import build_sample_filing_pdf


@pytest.fixture(scope="module")
def filing(tmp_path_factory):
    return build_sample_filing_pdf(tmp_path_factory.mktemp("numeric-evidence") / "filing.pdf")


@pytest.mark.parametrize(("formula", "claimed", "expected"), [
    ("(550 - cogs) / 550 * 100", -30.91, False),
    ("999", 999, False),
    ("3", 3, False),
    ("cogs + 1", 721, False),
    ("720.1", 720.1, False),
    ("cogs / profit * 100", 150, True),
    ("profit * 40%", 192, True),
    ("profit * 40%", 19200, False),
    ("profit * 36%", 172.8, False),  # FY2023 rate on the page, only FY2024 was bound.
    ("cogs − profit", 240, True),
])
def test_formula_with_bound_cells(filing, formula, claimed, expected):
    result = DocContext.open(filing).verify(
        operands=[
            {"name": "cogs", "value": 720, "row_label": "Cost of Goods Sold", "period": "FY2024"},
            {"name": "profit", "value": 480, "row_label": "Gross Profit", "period": "FY2024"},
            {"name": "margin", "value": 40, "unit": "%", "row_label": "Gross Margin", "period": "FY2024"},
        ],
        formula=formula, claimed_value=claimed,
    )
    assert result["verified"] is expected
    assert (result["checks"]["computation"] == "verified") is expected


@pytest.mark.parametrize(("text", "operand", "expected"), [
    ("Sales  1,420", {"value": 1421}, False),
    ("Sales  1,420", {"value": 1420}, True),
    ("3. Costs\nAmounts in millions", {"value": 3_000_000, "unit": "USD"}, False),
    ("Amounts in millions\n3. Costs", {"value": 3_000_000, "unit": "USD"}, False),
    ("Amounts in millions\nFY2025", {"value": 2_025_000_000, "unit": "USD"}, False),
    ("Sales  8\nAmounts in millions", {"value": 8_000_000, "unit": "USD"}, False),
    ("Amounts in millions\nSales  8", {"value": 8_000_000, "unit": "USD"}, True),
    ("Margin  40.0%", {"value": 0.4}, False),
    ("Amounts in millions\nMargin  40.0%", {"value": 40, "unit": "million"}, False),
    ("Ratio  0.4", {"value": 40, "unit": "%"}, False),
    ("Loss  −6.0", {"value": 6}, False),
    ("Loss  −6.0", {"value": "−6.0"}, True),
])
def test_operand_must_match_printed_evidence(text, operand, expected):
    report = verify_claim(PdfDocument.from_pages([text]), operands=[operand])
    assert report["verified"] is expected


@pytest.mark.parametrize(("formula", "claimed", "unit", "expected"), [
    ("1421", 1421, "", False),
    ("2026", 2026, "", False),
    ("999", 999, "", False),
    ("120 / 480", 25, "", False),
    ("120 / 480", 0.25, "", True),
    ("120 / 480 * 100", 25, "%", True),
    ("480 * 20%", 96, "", True),
    ("40", 40, "USD", False),
    ("480 * 30%", 144, "", False),  # Plain 30 on the page has no percent unit.
    ("40% - 20%", 20, "pp", True),
    ("1420", "invalid", "", False),
])
def test_formula_without_bound_operands(formula, claimed, unit, expected):
    doc = PdfDocument.from_pages(["FY2025\nSales  1,420\nProfit  120\nRevenue  480\n"
                                  "Old margin  20%\nNew margin  40%\nCost  30"])
    report = verify_claim(doc, formula=formula, claimed_value=claimed, claimed_unit=unit)
    assert report["verified"] is expected


def test_cli_and_mcp_reject_nearby_cells(filing, capsys):
    operand = {"name": "rev", "value": 1201, "row_label": "Total Revenue", "page": 2}
    assert cli_main(["verify-claim", str(filing), "--operands-json", json.dumps([operand])]) == 2
    assert json.loads(capsys.readouterr().out)["checks"]["operands"] == "failed"
    app = AnchorDocMCPApp(roots=[filing.parent])
    report = app.call_tool("doc_verify", {"path": str(filing), "operands": [operand]})
    assert report["verdict"] == "FAILED"
    report = app.call_tool("doc_verify", {"path": str(filing), "cited_pages": [2], "formula": "1201"})
    assert not report["operands_grounded"]


@pytest.mark.parametrize(
    "header,expected",
    [
        ("Years ended\nSeptember 29,\n2018\nSeptember 30,\n2017\nSeptember 24,\n2016", True),
        ("Fiscal years ended\n2018\n2017\n2016", True),
        ("", False),
        ("Years ended\n2018\n2018\n2017", False),
    ],
)
def test_stacked_years_and_missing_period(header, expected):
    doc = PdfDocument.from_pages([f"(in millions)\n{header}\nNet sales $ 265,595 $ 229,234 $ 215,639"])
    op = dict(row_label="Net sales", period="FY2018", unit="million", page=1, value=265595)
    result = verify_claim(doc, operands=[op])
    assert result["verified"] is expected
    wrong = verify_claim(doc, operands=[dict(op, value=229234)])
    assert not wrong["verified"]
    assert ("PERIOD_MISMATCH" if expected else "PERIOD_UNBOUND") in wrong["error_codes"]
    if expected:
        assert result["operands"][0]["line_anchor"] == f"p1:L{len(header.splitlines()) + 2:02d}"
