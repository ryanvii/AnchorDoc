# Evidence checks for text PDFs

Version 0.10.0 adds page-local quote verification and bounded follow-up for missing exhibits. They apply to `FactAdjudicator.audit_compliance_item`, `anchordoc audit` and `ProcurementAuditAdapter.audit_submission`. Numeric QA and the four MCP tools keep their existing interfaces.

## Try it

From the source checkout, install the package and run the offline pair. The example uses synthetic documents and scripted model outputs. Open the two HTML files to compare the evidence.

```sh
python3 -m pip install -e .
python3 examples/evidence_followup.py --out results/evidence
```

For a model-backed run, configure the model as described in the README. Edit [the sample checklist](../examples/evidence_checklist.json) first. A configured remote model receives the requirement and document excerpts. Use documents you can share with that provider.

```sh
anchordoc audit submission.pdf --checklist examples/evidence_checklist.json \
  --max-rounds 2 --max-extra-pages 6 --json audit.json --html audit.html --markdown audit.md
```

## Evidence contract

- An item can supply a `checks` list of independent obligations. Each entry has a `requirement`, optional boolean `material_required`, optional `search_terms` (a list of synonyms), and optional `constraints`. Every check must pass. Keep alternatives and exceptions together. Explicit checks define the scope of the decision, so include every mandatory part.
- Without a list, the first model response can split the requirement. Ordered text spans must reproduce it fully, ignoring whitespace. Invalid splits go to review. The original flat extractor format represents one obligation. A complete text partition cannot guarantee correct interpretation.
- Item-level `constraints` apply to every check. Use `entity`, `product` and `period` for literal identifiers. Each required value must occur in the same continuous quote, allowing case and whitespace normalization. For auto splits, model-suggested identifiers must also occur in the requirement or match a supplied constraint. Set constraints explicitly for critical checks. Co-occurrence alone cannot prove semantic ownership, aliases, date validity or signature authenticity.
- One quote must be grounded on one page of the supplied excerpts. The reader recovers physical page numbers even if the model omitted or misreported them. A literal response can have a verified quote and still lack the required exhibit. The model classifies the exhibit type and determines semantic coverage. A misclassified exhibit can still cause an error.
- On this development branch, when a separate exhibit is required, common English and Chinese declaration phrases such as “we fully comply” or “我方承诺” trigger a search for independent proof or manual review, even if the model labeled the quote as material. If the reader also supplies a complete issuance sentence in the same quote or an optional `exhibit_quote`, AnchorDoc checks that sentence against a single inspected page. It must name the required exhibit and contain every supplied identifier. Only the issuance sentence receives the citation. Contradictions, explicit deferrals and form issues keep their original precedence. Wording outside the supported patterns can still require manual review.
- A grounded explicit contradiction or an explicit deferral of required material can fail a mandatory check. Unresolved evidence, an unverified quote, or a scope mismatch goes to `needs_review`. Missing a search hit never establishes absence. Review remains necessary for image-only exhibits, seals and signatures.

## Search and budgets

The default PDF loader now reads bookmarks. Both the structural map and `DocContext.outline` prioritize shallower bookmark levels, sample evenly within the last level that fits, and return items in page order. Use `remaining_ranges` to visit skipped groups. Inferred headings are a fallback when bookmarks are absent. Cached text layers are refreshed on first use under the new extractor fingerprint.

For an explicit range such as “pages 21–260” or “第 21-260 页”, the zero-model locator samples the beginning, middle and end under a three-page budget. One slot keeps the first page and two keep both ends. A page window restricts the sample before selection. Model-based navigation can also rerank the candidates. Sampling can miss individual pages.

The first compliance read uses up to six selected pages, or all candidate pages on the `read_all` route. Each long page contributes one query-relevant contiguous excerpt of at most 3,600 characters. The extracted text index covers all pages. Only excerpts are used as evidence.

After the first read, each unresolved, searchable check supplies a query from its requirement, identifiers and alternate search terms. BM25 ranks unread pages with a positive lexical match. Pages are interleaved across checks, up to three per round. One model call reads each additional batch for the open checks. Previously supported checks remain fixed. Separate contradictions on unseen pages are not exhaustively searched.

For required material, the reader also follows possible continuations with at most 32 non-whitespace characters. Known section changes, a new bookmark, tables and document boundaries stop expansion. Readable fragments can fill unused follow-up slots for the same open obligation. Blank pages, page numbers and unread fragments appear in `meta.evidence.visual_review_pages`, even if the first page satisfies the text check. This is a heuristic. Blank separators can be flagged and unmarked section boundaries can be missed. A text pass does not clear the visual queue. There is no automatic OCR or proof of what an image contains.

The defaults allow two additional rounds and six additional pages **per item**. Use `max_rounds` and `max_extra_pages` in Python. Setting either to zero disables this loop. The limits exclude initial retrieval, its own locator follow-up, and the first read. The loop stops on complete coverage, decisive violation, a review-only issue, malformed split, no unread pages, no matching pages or budget exhaustion.

## Reading results

In JSON, `retrieval_trace` describes initial retrieval. `meta.evidence` records per-check quotes, pages, reasons, unresolved requirements, inspected and excerpted pages, search queries, round outcomes and the stop reason. For multi-check decisions the top-level quote and facts describe one representative check, prioritizing failures and open checks. Use `meta.evidence.checks` for the full record. The CLI exit code indicates command execution, so read the verdicts to decide which items need review.

## Calendar coverage

Use `period_coverage` on selected, verified fields for **one subject and one obligation**. Supply one field per string or separate them with newlines, commas or semicolons.

```python
from anchordoc import period_coverage

coverage = period_coverage(
    ["归属期 07-01~09-30", "填发日 10-15"],
    default_year=2025,
    required_months=3,
)
assert coverage["full_months"] == ["2025-07", "2025-08", "2025-09"]
assert coverage["meets_requirement"]
```

The helper accepts calendar quarters (`2025 Q3`), year-month fields (`2025-07`), month ranges and inclusive day ranges. Give the ending year explicitly for a cross-year interval. A yearless range requires `default_year`. Standalone dates, issue fields and invalid spans appear under `ignored`. Inspect that list before acting on the result.

Overlaps count once. `months` and `longest_consecutive` include partial months. `full_months` and `longest_full_run` require every day, including leap days. Only the latter run determines `meets_requirement`. The function returns the parsed `intervals` for inspection. It does not establish source authenticity, select a target window or change a compliance verdict.
