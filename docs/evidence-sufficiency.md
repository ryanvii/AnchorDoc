# When does a question need another page?

Evidence is sufficient for a particular question. An income statement can establish reported gross margin while leaving adjusted gross margin unresolved. This distinction matters when the adjustment changes the direction of a comparison.

## Reproduce the example

Follow the [quickstart](../README.md#quickstart) to run [the two-round example](../examples/quickstart_verify.py). It generates two synthetic filings. Only one includes Note 7.

| Source | FY2023 | FY2024 |
| --- | ---: | ---: |
| Revenue, page 2 | 1,050 | 1,200 |
| Cost of goods sold, page 2 | 672 | 720 |
| Restructuring charges included in cost of goods sold, page 6 | 105 | 12 |

All amounts are in millions of USD. Excluding restructuring charges reduces each year's costs. The adjustment is larger in FY2023, which changes the comparison.

| Calculation | FY2023 | FY2024 |
| --- | --- | --- |
| Reported margin | (1,050 − 672) / 1,050 = **36%** | (1,200 − 720) / 1,200 = **40%** |
| Adjusted margin | (1,050 − 672 + 105) / 1,050 = **46%** | (1,200 − 720 + 12) / 1,200 = **41%** |

The script searches for the initial pages, detects a relevant unresolved reference with `detect_unresolved_references` and searches for the first such reference. It reads up to two additional candidate pages. The script defines the row labels, years and formulas for this specific question.

Without Note 7, the four cells on page 2 still support the reported increase. The example returns `PARTIALLY_VERIFIED` and leaves the adjusted result open. A search that finds no evidence cannot prove that an adjustment is zero.

## Which component decides to keep reading?

| Workflow | Who requests more evidence? |
| --- | --- |
| Financial example | The [example script](../examples/quickstart_verify.py) runs the second search. |
| Checklist audit | The [audit workflow](evidence-audit.md#search-and-budgets) can request more pages within its round and page limits. |
| MCP | The [host agent](usage.md#mcp-clients) decides whether to call the tools again. |
| Structured claim | The [verifier](usage.md#checking-a-calculation) checks supplied evidence and reports the scope of its result. |

## When to stop reading

The [Progressive Document Navigation and Deterministic Verification](https://github.com/nibzard/awesome-agentic-patterns/blob/main/patterns/progressive-document-navigation-and-verification.md) pattern in **Awesome Agentic Patterns** uses AnchorDoc to illustrate how a verification result guides the next read.

- **Accept** the adjusted margin once all six inputs match their source rows, years and units, and the calculation checks out.
- **Correct** a conflicting input. If a value comes from the [wrong year](../README.md#python), show the conflicting cell and recompute with the correct one.
- **Read more** if a required input is missing and the page budget allows it. If the search ends without Note 7, report the verified figures and leave the adjustment unresolved.

The AnchorDoc maintainer contributed the pattern in [PR #196](https://github.com/nibzard/awesome-agentic-patterns/pull/196). The catalog lists it as `proposed` with a `low` evidence grade because the full workflow still needs independent replication.

## Open questions

How should a general reader distinguish a missing comparison year from one that is present under a different heading? When should it request a page image or stop for human review? These are research questions. A useful evaluation would pair documents with and without the required evidence and record incorrect acceptances, unnecessary page reads and unresolved cases separately.

[Multi-document checks](multi-document.md) · [Reader error analysis](../benchmarks/READERS.md) · [Release history](https://github.com/ryanvii/AnchorDoc/releases)
