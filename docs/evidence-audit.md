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
- On this development branch, when a separate exhibit is required, common English and Chinese declaration phrases such as “we fully comply” or “我方承诺” trigger a search for independent proof or manual review, even if the model labeled the quote as material. This conservative wording check can miss paraphrases and flag genuine documents containing declarations.
- A grounded explicit contradiction or an explicit deferral of required material can fail a mandatory check. Unresolved evidence, an unverified quote, or a scope mismatch goes to `needs_review`. Missing a search hit never establishes absence. Review remains necessary for image-only exhibits, seals and signatures.

## Search and budgets

The initial locator is unchanged. The first compliance read uses up to six selected pages, or all candidate pages on the `read_all` route. Each long page contributes one query-relevant contiguous excerpt of at most 3,600 characters. The extracted text index covers all pages. Only excerpts are used as evidence.

After the first read, each unresolved, searchable check supplies a query from its requirement, identifiers and alternate search terms. BM25 ranks unread pages with a positive lexical match. Pages are interleaved across checks, up to three per round. One model call reads each additional batch for the open checks. Previously supported checks remain fixed. Separate contradictions on unseen pages are not exhaustively searched.

The defaults allow two additional rounds and six additional pages **per item**. Use `max_rounds` and `max_extra_pages` in Python. Setting either to zero disables this loop. The limits exclude initial retrieval, its own locator follow-up, and the first read. The loop stops on complete coverage, decisive violation, a review-only issue, malformed split, no unread pages, no matching pages or budget exhaustion.

## Reading results

In JSON, `retrieval_trace` describes initial retrieval. `meta.evidence` records per-check quotes, pages, reasons, unresolved requirements, inspected and excerpted pages, search queries, round outcomes and the stop reason. For multi-check decisions the top-level quote and facts describe one representative check, prioritizing failures and open checks. Use `meta.evidence.checks` for the full record. The CLI exit code indicates command execution, so read the verdicts to decide which items need review.
