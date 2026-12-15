"""Deterministic calendar coverage for caller-selected evidence fields."""
from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Sequence
from datetime import date

# Match a whole field. Never search for arbitrary dates in surrounding prose.
_LABEL = re.compile(
    r"(?:reporting period|coverage(?: period)?|period|所属期(?:间)?|归属期(?:间)?|覆盖期(?:间)?|报告期|期间)"
    r"[\s:：]*", re.I,
)
_ISSUE = re.compile(r"issued?(?:\s+(?:date|on))?|printed(?:\s+on)?|签发(?:日期|日)?|填发(?:日期|日)?|开具日期|打印日期", re.I)
_DATE = r"(?:(\d{4})[-./年])?(\d{1,2})(?:[-./月](\d{1,2})日?|月)?"
_SPAN = re.compile(_DATE + r"(?:\s*(?:[~～至到–—]|\.\.|\s-\s|to)\s*" + _DATE + r")?", re.I)
_QUARTER = re.compile(r"(\d{4})\s*(?:Q([1-4])|年(?:第)?([1-4])季度)", re.I)


def _month_id(year: int, month: int) -> int:
    return year * 12 + month - 1


def _name(key: int) -> str:
    year, m = divmod(key, 12)
    return f"{year:04d}-{m + 1:02d}"


def _longest(keys: list[int]) -> int:
    best = run = 0
    previous = None
    for key in keys:
        run = run + 1 if previous == key - 1 else 1
        best = max(best, run)
        previous = key
    return best


def _interval(field: str, year: int | None) -> tuple[date, date]:
    value = _LABEL.sub("", field, count=1) if _LABEL.match(field) else field
    quarter = _QUARTER.fullmatch(value)
    if quarter:
        y = int(quarter[1])
        end = 3 * int(quarter[2] or quarter[3])
        return date(y, end - 2, 1), date(y, end, monthrange(y, end)[1])
    m = _SPAN.fullmatch(value)
    if not m or not (m[1] or year) or (not m[5] and (m[3] or not m[1])):
        raise ValueError("Expected a year-month, a quarter or an explicit range")
    y1, m1 = int(m[1] or year), int(m[2])
    y2, m2 = int(m[4] or y1), int(m[5] or m1)
    if bool(m[3]) != bool(m[6]):
        raise ValueError("Mixed precision")
    start = date(y1, m1, int(m[3] or 1))
    end = date(y2, m2, int(m[6] or monthrange(y2, m2)[1]))
    if end < start:
        raise ValueError("Reversed interval")
    return start, end


def period_coverage(
    text: str | Sequence[str], *, default_year: int | None = None, required_months: int | None = None
) -> dict:
    """Union inclusive intervals and count consecutive fully covered calendar months.

    Supply verified fields from one scope. A yearless range requires default_year.
    This helper does not verify provenance or change the verdict of an audit.
    """
    if default_year is not None and (type(default_year) is not int or not 1 <= default_year <= 9999):
        raise ValueError("default_year must be a valid year")
    if required_months is not None and (type(required_months) is not int or required_months < 1):
        raise ValueError("required_months must be a positive integer")
    fields = [text] if isinstance(text, str) else text
    if not isinstance(fields, Sequence) or not all(isinstance(s, str) for s in fields):
        raise TypeError("Expected a string or sequence of strings")
    intervals, ignored, spans = [], [], []
    for line in fields:
        for raw in re.split(r"[\n;,，；。]|\s+(?=" + _ISSUE.pattern + r")", line, flags=re.I):
            field = raw.strip()
            if not field:
                continue
            if _ISSUE.match(field):
                ignored.append({"text": field, "reason": "issue_date"})
                continue
            try:
                start, end = _interval(field, default_year)
            except ValueError:
                ignored.append({"text": field, "reason": "invalid_or_ambiguous"})
                continue
            intervals.append({"text": field, "start": start.isoformat(), "end": end.isoformat()})
            spans.append((start, end))

    merged = []
    for a, b in sorted(spans):
        if merged and (a - merged[-1][1]).days <= 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    touched, full = set(), []
    for a, b in merged:
        first, last = _month_id(a.year, a.month), _month_id(b.year, b.month)
        touched.update(range(first, last + 1))
        first += a.day != 1
        last -= b.day != monthrange(b.year, b.month)[1]
        full.extend(range(first, last + 1))
    keys = sorted(touched)
    missing = [k for k in range(keys[0], keys[-1]) if k not in touched] if keys else []
    longest = _longest(full)
    return {
        "months": [_name(k) for k in keys],
        "count": len(keys),
        "longest_consecutive": _longest(keys),
        "missing_months": [_name(k) for k in missing],
        "full_months": [_name(k) for k in full],
        "longest_full_run": longest,
        "meets_requirement": longest >= required_months if required_months is not None else None,
        "intervals": intervals,
        "ignored": ignored,
    }
