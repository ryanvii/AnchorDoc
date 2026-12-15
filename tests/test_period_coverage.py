import pytest

from anchordoc import period_coverage


@pytest.mark.parametrize("text", [
    "归属期 07-01~09-30 填发日 10-15",
    "所属期：2025年7月1日至2025年9月30日，签发日期：2025-10-15",
    "Reporting period: 2025/07/01 to 2025/09/30\nIssued on 2025-10-15",
    "2025年7月至9月", "2025 Q3", "2025年第3季度", "2025-07..2025-09",
])
def test_three_full_months(text):
    data = period_coverage(text, default_year=2025, required_months=3)
    assert data["months"] == data["full_months"] == ["2025-07", "2025-08", "2025-09"]
    assert data["meets_requirement"] and data["longest_full_run"] == 3


def test_union_duplicate_overlapping_adjacent_and_cross_year():
    fields = ["2023-12-01~2024-01-20", "2024-01-15~2024-02-20", "2024-02-21~02-29", "2024-01"]
    data = period_coverage(fields, required_months=3)
    assert data["full_months"] == ["2023-12", "2024-01", "2024-02"]
    assert data["count"] == 3 and data["meets_requirement"]
    assert data["intervals"][2]["end"] == "2024-02-29"


def test_partial_and_gapped_months_do_not_satisfy_full_run():
    fields = ["2025-01-01~01-05", "2025-01-07~01-31", "2025-02", "2025-04", "Issue date: 2025-03"]
    data = period_coverage(fields, required_months=2)
    assert data["count"] == 3 and data["longest_consecutive"] == 2
    assert data["missing_months"] == ["2025-03"] and data["longest_full_run"] == 1
    assert data["ignored"][0]["reason"] == "issue_date"
    assert not data["meets_requirement"]


def test_no_invented_year_day_or_invalid_period():
    fields = ["07-01~09-30", "签发日 2025-10-15", "2025-02-29~03-31", "2025-11~02",
              "2025-01-20", "2025-03~04-05", "2024-00", "2024-02-01~2024-01-31"]
    result = period_coverage(fields)
    assert result["count"] == 0 and len(result["ignored"]) == len(fields)
    assert result["meets_requirement"] is None
    with pytest.raises(ValueError):
        period_coverage([], required_months=True)
    with pytest.raises(ValueError):
        period_coverage([], default_year=0)
