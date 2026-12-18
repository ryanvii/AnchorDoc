# Using AnchorDoc

[Overview](../README.md) · [简体中文](../README_ZH.md) · [Audit a checklist](evidence-audit.md) · [Check multiple documents](multi-document.md)

Use Python 3.10 or later. For your own documents, install with `python -m pip install -U anchordoc`. For the bundled examples, follow the [source quickstart](../README.md#quickstart) and stay in the repository root. The shell examples use macOS or Linux. On Windows, activate a virtual environment in PowerShell with `.venv\Scripts\Activate.ps1`.

If a command behaves differently from the example, check `python -m pip show anchordoc`. Run `python -m anchordoc.cli --help` with the same interpreter to avoid picking up an older executable on your PATH.

## Reading a PDF locally

The [sample filing](../benchmarks/numeric-spot-check/filing.pdf) has three pages. Run `anchordoc outline benchmarks/numeric-spot-check/filing.pdf` to list them. The printed numbers on a page can differ from the physical PDF order. Use **one-based physical pages** for verification.

```python
from anchordoc import DocContext

doc = DocContext.open("benchmarks/numeric-spot-check/filing.pdf")
hits = doc.locate("Total revenue", k=1)["hits"]
if hits:
    print(doc.read(pages=[hits[0]["p"]]))
```

The first hit is a candidate. Check row labels, column headers and units before using its values. A reference such as `p2:L05` identifies a line of extracted text. Recheck the rendered page if columns appear merged or symbols are missing.

## Checking a calculation

On page 2, FY2025 revenue is 1,420 million USD and cost of goods sold is 880 million USD. This command checks both cells and recomputes gross profit.

```sh
anchordoc verify-claim benchmarks/numeric-spot-check/filing.pdf \
  --operands-json '[
    {"name":"rev","value":1420,"unit":"million","row_label":"Total revenue","period":"FY2025","page":2},
    {"name":"cost","value":880,"unit":"million","row_label":"Cost of goods sold","period":"FY2025","page":2}
  ]' \
  --formula 'rev - cost' --claimed-value 540 --claimed-unit million
```

The JSON report should show `VERIFIED` and `verified_scope` of `["operands", "computation"]`. No free-text claim was checked. Change the revenue to `1421` and the claimed result to `541`. The arithmetic still works, but the wrong fiscal year causes `PERIOD_MISMATCH`.

| Verdict | How to read it |
| --- | --- |
| `VERIFIED` | The requested checks passed. Inspect `verified_scope` before relying on the result. |
| `PARTIALLY_VERIFIED` | Check `warning_codes` for what remains unresolved. |
| `FAILED` | Inspect `error_codes` and `diagnostics` for a failed check. |
| `UNVERIFIED` | No quote, operand or formula was available to check. |

For completed checks, the CLI exits with 0 for `VERIFIED` and 2 for other verdicts. Inspect the JSON to distinguish a failed check from a command-line error.

- Pass `--quote` for copied text. A matching quote establishes that the text occurs in the document. It may still be irrelevant to the question.
- Supply each data value as a named operand. A number inserted directly into a formula can trigger `FORMULA_OPERAND_UNBOUND`. A ratio multiplied by 100 to express a percentage is a supported conversion.
- Use `%` for relative change and `pp` for a difference in percentage points. A change from 36% to 40% is 4 percentage points.
- To exercise known failure cases, run `python benchmarks/run_adversarial_verify.py`. The [synthetic suite](../benchmarks/run_adversarial_verify.py) checks regressions. It cannot estimate the error rate on a new collection of PDFs.

## MCP clients

For a client that accepts `mcpServers`, merge this entry into its configuration. Install [uv](https://docs.astral.sh/uv/) and replace the path with a dedicated PDF directory. The first `uvx` run may download packages.

```json
{
  "mcpServers": {
    "anchordoc": {
      "command": "uvx",
      "args": ["anchordoc", "mcp", "--root", "/path/to/pdfs"]
    }
  }
}
```

The server uses stdio. Pass an absolute PDF path under an allowed root on the first call. Reuse the returned `doc_id` for subsequent calls.

| Tool | Use |
| --- | --- |
| `doc_outline` | Inspect sections and page labels. |
| `doc_locate` | Search for a term, row or page reference. |
| `doc_read` | Read up to five pages per call with line anchors or request images. |
| `doc_verify` | Check quotes or pass named operands, a formula and a claimed value. |

The host agent decides when to request more pages. The tools do not edit the input files. The server can cache document data locally. Limit access to the intended directory and review your client's handling of document excerpts. [Server metadata](../server.json) · [Tool schemas](../anchordoc/mcp_server.py)

## Model-backed queries

`query` and `audit` use a configured model. Set `ANCHORDOC_LLM_BASE` to an OpenAI-compatible API base URL and `ANCHORDOC_LLM_MODEL` to the model name. Supply credentials through `ANCHORDOC_LLM_KEY` or `ANCHORDOC_LLM_KEY_FILE`. Keep secrets out of source control. A remote provider receives excerpts and, with `--vision`, may also receive rendered pages.

```sh
anchordoc query benchmarks/numeric-spot-check/filing.pdf \
  "What was gross profit in FY2025?" --html report.html
```

Review the cited pages in the HTML report. Treat the local cache and exported reports as document data. For checklist reviews, start with the [offline example](evidence-audit.md#try-it) that uses scripted model responses. For multiple PDFs, see [document roles and manifests](multi-document.md).

## Restore and trace

From the repository root, choose a new output directory.

```sh
python -m pip install -e '.[restore]'
python examples/restore_and_trace.py results/filing
```

| File | Contents |
| --- | --- |
| `restored.docx` | Editable text and reconstructed layout |
| `model.json` | Original PDF text, coordinates and source references |
| `report.json` | Diagnostics and conversion warnings |

The [example](../examples/restore_and_trace.py) opens the original page text in `model.json` and checks both revenue figures. Word can repaginate the document. The reference `p2:L05` still points to PDF page 2. Restore uses PyMuPDF, python-docx and lxml and runs separately from the MCP server. See [implementation notes and limitations](restore-experiment.md) and [third-party notices](../THIRD_PARTY/README.md).

## Further reading

- [How the footnote example works](evidence-sufficiency.md) · [Retrieval architecture](../assets/architecture.svg)
- [English walkthrough](https://github.com/ryanvii/AnchorDoc/releases/download/v0.9.1/anchordoc_launch_en.mp4) · [中文演示](https://github.com/ryanvii/AnchorDoc/releases/download/v0.9.1/anchordoc_launch_zh.mp4) (recorded for v0.9.1)
- [Benchmark methodology](../benchmarks/LEADERBOARD.md) · [Official PageIndex SDK spot check](../benchmarks/LEADERBOARD.md#numeric-claim-check-with-the-official-pageindex-sdk) · [Release history](https://github.com/ryanvii/AnchorDoc/releases)
