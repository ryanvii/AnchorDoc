# Multi-document evidence checks (development branch)

Use a separate manifest for each organization or submission. A case includes the governing PDFs, any explicitly linked amendments, and the exhibits that may support it. A public reference always contains both a document ID and a 1-based physical page. Only PDFs below the manifest directory are accepted. Only use manifests and files you trust.

## Run the paired example

```sh
python3 -m pip install -e ".[dev]"
python3 benchmarks/run_evidence_pairs.py --out results/pairs
```

Open `results/pairs/complete/manifest.json` and `results/pairs/missing/manifest.json`. In both examples a rule PDF contains an example receipt, and a submission contains a textual response. Only the complete case includes the required receipt in an eligible exhibit. The literal fixture reader checks the format of the supplied text. It receives no expected status, path or unseen page.

To use a configured model on one case, run the following from this checkout. The remote provider, if configured, receives the text of the requirement and selected excerpts. The CLI requires explicit opt-in for model-backed items.

```sh
anchordoc audit-set results/pairs/complete/manifest.json --model-audit \
  --top-k 1 --max-rounds 2 --max-extra-pages 6 --json results/decision.json
```

- Each entry in `documents` has a unique `id`, a relative PDF `path` and one of three roles. Only `evidence` enters the retrieval pool. Each item starts with a `rule` source containing a document ID, page and verbatim quote.
- An ordered `amendments` list contains complete replacements for that item. Every entry references a PDF of role `amendment` and explicitly names the prior document in `replaces`. AnchorDoc verifies each quote against the pinned page. Broken links and ungrounded clauses go to review. An unknown document, illegal role or impossible page invalidates the manifest.
- The last valid source provides the complete requirement and its own optional `constraints`, `mandatory` flag and [checks](evidence-audit.md). The caller is responsible for selecting the applicable clause and declaring the correct replacement order. The engine does not infer legal precedence or merge partial amendments.
- A single global page budget applies across evidence files per item. `top_k` is the initial limit, followed by bounded searches for missing proof. Citations are checked against each page separately. Text matches do not authenticate signatures or corporate identity. Check the separate `visual_review` list for potential scan continuations. It uses document IDs and local physical pages, and never extends an attachment into another file. Record all blockers before relying on the result.

## Search without a model

```python
from anchordoc import DocumentSet, PdfDocument

docs = {name: PdfDocument.from_pdf(name + ".pdf") for name in ("Acme_2023", "Acme_2024")}
library = DocumentSet(docs, {name: "evidence" for name in docs})
print(library.search("How much revenue did Acme earn in FY2024?", top_k=5))
```

The default `auto` mode uses document IDs, issuer initials, years and quarters to prioritize filings. Use meaningful IDs such as `Acme_2024_10K`. English financial cues can bring income statements, balance sheets and cash flows into the same page budget. Repeated headings can surface a second page of a split statement. These are ranking hints only. An ambiguous abbreviation, an unusual filing name or a question about a footnote can lead to a wrong page. Use `mode="collection"` for the prior lexical ranking with page cards and ID bonuses. See the [retrieval evaluation](../benchmarks/COLLECTION.md).

## Verify a calculation across two PDFs

Save the JSON below alongside the two PDFs and run `anchordoc audit-set calculation.json`. This path uses no LLM. Both operand references must match independently, including the label, any supplied period and numeric scale. A match in a different document or on another page cannot rescue a bad operand. Formulas use the existing arithmetic checks. Use compatible units and currencies. The calculation checks printed values and arithmetic, without independently validating the business definition of the formula.

```json
{
  "documents": [
    {"id": "sales", "role": "evidence", "path": "sales.pdf"},
    {"id": "cost", "role": "evidence", "path": "cost.pdf"}
  ],
  "calculations": [{
    "id": "profit",
    "operands": [
      {"document": "sales", "page": 1, "name": "sales", "row_label": "Revenue", "period": "FY2025", "unit": "million", "value": 1420},
      {"document": "cost", "page": 1, "name": "cost", "row_label": "Expenses", "period": "FY2025", "unit": "million", "value": 920}
    ],
    "formula": "sales - cost",
    "claimed_value": 500
  }]
}
```
