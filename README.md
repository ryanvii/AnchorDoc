<div align="center">

<img src="https://raw.githubusercontent.com/ryanvii/AnchorDoc/main/assets/logo_400.png" width="72" height="72" alt="">

# AnchorDoc

**Find evidence in long PDFs and check AI answers against the original page.**

[![PyPI](https://img.shields.io/pypi/v/anchordoc.svg)](https://pypi.org/project/anchordoc/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](pyproject.toml)
[![CI](https://github.com/ryanvii/AnchorDoc/actions/workflows/ci.yml/badge.svg)](https://github.com/ryanvii/AnchorDoc/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[简体中文](README_ZH.md) · [Quickstart](#quickstart) · [MCP](#mcp) · [Python](#python) · [Restore](#restore) · [Benchmarks](#benchmarks)

**[Try the Apple balance sheet demo](https://ryanvii.github.io/AnchorDoc/) · [Watch in 20 seconds](https://ryanvii.github.io/AnchorDoc/demo.mp4)**

The subtraction is correct. Can you spot why the answer is off by $8.466 billion?

</div>

AnchorDoc lets agents read PDFs in stages. Start with the outline, search for a row or footnote, then check the quoted text and recalculate the answer. Each matched value points back to a page and line.

For PDFs with extractable text, navigation, lexical search and verification run locally without an LLM or vector database. Use them on their own or after an existing RAG pipeline.

## AnchorDoc vs. chunk-based RAG

Across 150 FinanceBench questions on 84 filings, AnchorDoc outperformed the BGE baseline by **46 percentage points** in end-to-end accuracy.

| Method | All evidence pages in top 5 | Answer accuracy | Avg. prompt tokens |
| --- | ---: | ---: | ---: |
| Keyword RAG (BM25) | 32.0% | 33.3% | 1,313 |
| Vector RAG (BGE) | 48.7% | 39.3% | ~1,400 |
| **AnchorDoc v0.6** | **89.3%** | **85.3%** | 10,780 |

All three used `deepseek-v4-flash`. AnchorDoc retrieved more complete evidence at the cost of more prompt tokens per question. [Methodology and historical results](benchmarks/LEADERBOARD.md#11-retrieval--end-to-end-comparison-all-150--150-official-questions)

## Quickstart

**Did gross margin improve after excluding restructuring charges?** The income statement alone suggests it did. Note 7 on page 6 changes the answer.

| Evidence | FY2023 | FY2024 | Change |
| --- | ---: | ---: | ---: |
| Reported margin on page 2 | 36% | 40% | **+4 percentage points** |
| Adjusted margin using Note 7 on page 6 | 46% | 41% | **−5 percentage points** |

Run the [example](examples/quickstart_verify.py) with Python 3.10+ and Git on macOS or Linux. It creates two synthetic filings and needs no API key.

```sh
git clone --depth 1 https://github.com/ryanvii/AnchorDoc.git
cd AnchorDoc
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python examples/quickstart_verify.py
```

With Note 7, the example follows the reference and verifies the decline using six cells across two pages. Without the note, it returns `PARTIALLY_VERIFIED`. The reported figures still check out, but the adjustment lacks evidence.

To skip the clone and use your own PDF, install with `python -m pip install anchordoc` and run `anchordoc outline report.pdf`.

[How the calculation works](docs/evidence-sufficiency.md) · [Reproduce the Apple check](docs/playground.md) · [CLI guide](docs/usage.md)

## MCP

Install [uv](https://docs.astral.sh/uv/), replace `/path/to/pdfs` with a directory you want to share, and run the command for your client.

```sh
# Claude Code
claude mcp add anchordoc -- uvx anchordoc mcp --root /path/to/pdfs

# Codex CLI
codex mcp add anchordoc -- uvx anchordoc mcp --root /path/to/pdfs
```

> Find FY2025 revenue in the annual report. Show the row, year header and page. Check that the number comes from the FY2025 column.

The server offers four read-only tools. `doc_outline` maps the document, `doc_locate` finds candidate pages, `doc_read` returns selected content and `doc_verify` checks citations and calculations. The server makes no model calls. Your client may send excerpts to its provider.

[JSON configuration](docs/usage.md#mcp-clients) · [MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=anchordoc)

## Python

**Right page, wrong year.** In a [second sample PDF](benchmarks/numeric-spot-check/filing.pdf#page=2), page 2 lists revenue of **1,420** for FY2025 and **1,421** for FY2024, in millions of dollars. Try verifying the wrong year's figure from the repository root.

```python
from anchordoc import DocContext

doc = DocContext.open("benchmarks/numeric-spot-check/filing.pdf")
page = doc.locate("Total revenue", k=1)["hits"][0]["p"]
result = doc.verify(operands=[{
    "name": "revenue", "row_label": "Total revenue", "page": page,
    "period": "FY2025", "value": 1421, "unit": "million",
}])
print(result["verdict"], result["error_codes"], result["operands"][0]["line_anchor"])
```

```text
FAILED ['PERIOD_MISMATCH'] p2:L05
```

Change `1421` to `1420` and this check passes. `p2:L05` means PDF page 2, extracted line 5. Inspect `verified_scope` to see exactly what passed. Matching a number or quote alone cannot establish the meaning of an entire answer.

[Check a formula and interpret verdicts](docs/usage.md#checking-a-calculation)

## More workflows

| Task | Guide |
| --- | --- |
| Ask a question and export an HTML report with page images | [Model configuration and queries](docs/usage.md#model-backed-queries) |
| Follow up when a submission promises compliance but lacks a receipt | [Checklist audits and search limits](docs/evidence-audit.md) |
| Check amounts across filings or apply amendments to a rule | [Multiple documents](docs/multi-document.md) |

## Restore

The optional, experimental converter creates an editable Word file, a JSON map of source coordinates and a diagnostic report. Choose a new output directory.

```sh
python -m pip install 'anchordoc[restore]'
python -m anchordoc.restore input.pdf results/my-document
```

Image-only scans need OCR first. Wide tables may become paragraphs. [Trace a Word passage back to the PDF](docs/usage.md#restore-and-trace) · [Third-party notices](THIRD_PARTY/README.md)

## Benchmarks

These results come from earlier model-backed evaluations. Each row measures a different task. For a local check of the verifier alone, run [the synthetic regression suite](benchmarks/run_adversarial_verify.py).

| Dataset | Sample | Metric | Result |
| --- | --- | --- | ---: |
| FinanceBench | 150 questions, 84 filings | End-to-end accuracy | 85.3% |
| MMLongBench-Doc | 101 questions, 7 PDFs | Overall accuracy | 68.3% |
| ContractNLI-Long | 150 test cases | Macro F1 | 81.3% |

[Versions, baselines and reproduction](benchmarks/LEADERBOARD.md) · [Cross-file retrieval](benchmarks/COLLECTION.md) · [Error analysis](benchmarks/READERS.md)

## Our contribution to Awesome LLM Apps

We contributed [Financial Claim Verifier](https://github.com/Shubhamsaboo/awesome-llm-apps/tree/main/rag_tutorials/financial_claim_verifier) to [Awesome LLM Apps](https://github.com/Shubhamsaboo/awesome-llm-apps). The standalone tutorial shows how correct arithmetic on the wrong year's figures yields a **30%** margin instead of **25%**. It runs independently of AnchorDoc. [Merged PR #1570](https://github.com/Shubhamsaboo/awesome-llm-apps/pull/1570)

---

[Apache 2.0](LICENSE) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Citation](CITATION.cff) · [DOI](https://doi.org/10.5281/zenodo.24453580)

<!-- mcp-name: io.github.ryanvii/anchordoc -->
