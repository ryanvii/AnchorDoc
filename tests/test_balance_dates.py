"""Regression cases for statement dates broken across PDF text lines."""
import pytest

from anchordoc import PdfDocument, verify_claim

HEADER = "Consolidated Balance Sheets (Unaudited)\n(In millions)"
DATES = "September 28,\n2024\nSeptember 30,\n2023"


def check(value, dates=DATES, heading=HEADER, row="Cash 152,987 143,566", **extras):
    text = f"{heading}\n{dates}\nASSETS:\nCurrent assets:\n{row}"
    operand = dict(page=1, period="FY2024", row_label="Cash", unit="million", value=value)
    return verify_claim(PdfDocument.from_pages([text]), operands=[{**operand, **extras}])


def test_balance_date_columns_keep_physical_lines():
    good = check(152987)
    assert good["verified"]
    assert good["operands"][0]["line_anchor"] == "p1:L09"
    assert check(143566, period="FY2023")["verified"]
    assert "PERIOD_MISMATCH" in check(143566)["error_codes"]
    assert not check(152987, unit="billion")["verified"]


@pytest.mark.parametrize("dates", [
    "March 31,\n2024\nDecember 31,\n2024",
    DATES + "\nSeptember 28,\n2024\nSeptember 30,\n2023",
    "February 31,\n2024\nFebruary 28,\n2023",
    DATES + "\nSeptember 29,",
    "September 28,\n2024",
    "2024\n2023",
])
def test_repeated_or_ambiguous_dates_are_unbound(dates):
    assert not check(152987, dates=dates)["verified"]


@pytest.mark.parametrize("row", ["Cash 152,987", "Cash (1) 152,987 143,566",
                                 "Other 8 9\n(In millions)\nCash 152,987 143,566",
                                 "Other 8 9\nNotes\nCash 152,987 143,566"])
def test_unaligned_row_is_not_positional(row):
    assert not check(152987, row=row)["verified"]


def test_date_scope_is_limited():
    assert not check(152987, heading="Quarterly results\n(In millions)")["verified"]
    assert not check(152987, heading="Balance sheets")["verified"]
