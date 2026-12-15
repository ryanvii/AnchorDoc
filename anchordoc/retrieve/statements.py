"""Retrieve complementary statement pages for English financial questions.

Intent rules choose statement families, never company names, benchmark IDs or page positions.
"""

from __future__ import annotations

import re
from functools import cached_property

from ..docbase import PdfDocument

# Query cues and independent page-side signals. Each family contributes at most
# one primary page per filing, followed by continuation pages and lexical hits.
_CUES = {
    "income": (
        r"income statements?|p&l|roa|roe|statements? of (?:income|operations|earnings)|revenues?|"
        r"net sales|profits?|net income|gross margins?|operating income|ebitda|cogs|"
        r"cost of (?:sales|goods)|turnover|return on|days (?:payable|sales|inventory)|"
        r"cash conversion cycle|dividend payout|capital[ -]intensive|earnings per share"
    ),
    "balance": (
        r"balance sheets?|roa|roe|financial position|assets?|liabilities|inventor(?:y|ies)|"
        r"working capital|receivables?|payables?|turnover|cash conversion cycle|return on equity|"
        r"pp&e|property,? plant|debt[ -]to|current ratio|quick ratio|capital[ -]intensive"
    ),
    "cash": (
        r"cash flows?|cash (?:from|provided|used)|cash dividends?|cash paid|capital expenditures?|"
        r"capex|depreciation|amortization|ebitda|repurchases?|dividend payout|capital[ -]intensive"
    ),
}
_TITLES = {
    "income": r"(?:statements? of (?:income|operations|earnings|profit)|income statements?)",
    "balance": r"(?:balance sheets?|statements? of financial (?:position|condition))",
    "cash": r"(?:statements? of cash flows?|cash flow statements?)",
}
_MARKERS = {
    "income": [
        r"revenues?|net sales",
        r"cost of (?:revenues?|sales|goods)",
        r"operating (?:income|profit|loss|expenses)",
        r"(?:per|weighted.average) share|earnings per",
        r"net (?:income|earnings|loss)",
        r"income tax",
    ],
    "balance": [
        r"total assets",
        r"current liabilities",
        r"total liabilities",
        r"(?:shareholders?|stockholders?)[’' ]* equity",
        r"receivable",
        r"property,? plant|inventor(?:y|ies)",
    ],
    "cash": [
        r"operating activities",
        r"investing activities",
        r"financing activities",
        r"depreciation",
        r"cash (?:and|equivalents)",
        r"capital expenditure|purchase[s]? of property",
    ],
}
_HEAD = {k: re.compile(v, re.I) for k, v in _TITLES.items()}
_ROWS = {k: [re.compile(p, re.I) for p in patterns] for k, patterns in _MARKERS.items()}


def needs(query: str) -> list[str]:
    return [kind for kind, pattern in _CUES.items() if re.search(r"\b(?:" + pattern + r")\b", query, re.I)]


class StatementPages:
    """Lazy scoring by source file. Do not scan unrelated filings for each query."""

    def __init__(self, document: PdfDocument):
        self.doc = document

    @cached_property
    def primary(self) -> dict[str, list[int]]:
        best = {}
        titled = {kind: set() for kind in _ROWS}
        for number, raw in enumerate(self.doc.pages, 1):
            text = raw.casefold()
            if len(re.findall(r"\d[\d,.]*", text)) < 10:
                continue
            head = " ".join(text[:650].split())
            lines = [" ".join(line.split()) for line in text.splitlines()[:12]]
            for kind, patterns in _ROWS.items():
                matches = sum(bool(p.search(text)) for p in patterns)
                has_title = bool(_HEAD[kind].search(head))
                standalone = any(_HEAD[kind].match(line.removeprefix("consolidated ")) for line in lines)
                if standalone:
                    titled[kind].add(number)
                if matches < (1 if standalone else 2 if has_title else 4):
                    continue
                score = (
                    matches
                    + 4 * has_title
                    + 4 * standalone
                    + int("consolidated" in head)
                    + 2 * ("accompanying notes" in text or "notes to consolidated" in text[-400:])
                )
                if score > best.get(kind, (0, 0))[0]:
                    best[kind] = score, number
        # Split statements repeat their own heading, whereas adjacent notes
        # or the next financial statement must not displace other evidence.
        result = {}
        for kind, (_, number) in best.items():
            related = [p for p in (number - 1, number + 1) if p in titled[kind] and number in titled[kind]]
            result[kind] = [number, *related]
        return result


def route_filings(keys: list[str], query: str) -> list[str]:
    """Prefer explicit names and periods. Ties preserve the lexical ranking."""
    words = re.findall(r"[^\W_]+", query.casefold())
    phrases = {"".join(words[i : i + n]) for i in range(len(words)) for n in range(1, 6)}
    years = re.findall(r"(?:19|20)\d{2}", query)
    quarter = re.search(r"q([1-4])", query, re.I)
    acronyms = {w.lower() for w in re.findall(r"[A-Za-z]+", query) if len(w) >= 2 and w.isupper()}
    # An ampersand or lowercase 'n' can join issuer initials (A&B, AnB).
    acronyms.update(w.replace("&", "n").lower() for w in re.findall(r"\b[A-Z](?:[&n][A-Z])+\b", query))
    scores = {}
    for key in keys:
        parts = re.findall(r"[^\W_]+", key.casefold())
        labels = []
        for part in parts:
            if re.search(r"\d{4}", part) or part in {"10k", "8k", "10q", "earnings"}:
                break
            labels.append(part)
        label = "".join(labels)
        if len(label) < 2:
            continue
        initials = [s[0] for s in labels]
        if label in phrases:
            score = 10
        elif len(labels) > 1 and {"".join(initials), "n".join(initials)} & acronyms:
            score = 8
        elif any(len(w) >= 3 and label.startswith(w) for w in acronyms):
            score = 6
        else:
            continue
        if years:
            score += 5 if max(years) in key else (2 if any(y in key for y in years) else 0)
        if quarter:
            score += 3 * (quarter[0].lower() in key.lower())
        elif years or re.search(r"10-?k\b", query, re.I):
            score += 2 * ("10k" in parts)
        if "earnings" in parts and re.search(r"earnings (?:call|release)|press release", query, re.I):
            score += 4
        scores[key] = score
    peak = max(scores.values(), default=0)
    return [k for k, v in scores.items() if v == peak]
