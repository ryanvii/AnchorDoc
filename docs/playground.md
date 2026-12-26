# Checking a claim against Apple's balance sheet

[Try it in English](https://ryanvii.github.io/AnchorDoc/) · [中文版](https://ryanvii.github.io/AnchorDoc/?lang=zh) · [20-second video](https://ryanvii.github.io/AnchorDoc/demo.mp4)

**What were Apple's current assets excluding inventories on September 28, 2024?**

[Apple's FY2024 fourth-quarter financial statements, page 2](https://www.apple.com/newsroom/pdfs/fy2024-q4/FY24_Q4_Consolidated_Financial_Statements.pdf#page=2) show both dates side by side. Amounts are in millions of US dollars. The last row below is our calculation.

| Item | Sep 28, 2024 | Sep 30, 2023 | Source |
| --- | ---: | ---: | --- |
| Total current assets | 152,987 | 143,566 | `p2:L16` |
| Inventories | 7,286 | 6,331 | `p2:L14` |
| Current assets less inventories | **145,701** | **137,235** | Subtraction |

The **Wrong year** example deliberately copies both 2023 values. Every number appears on the cited page and the subtraction works, yet the answer is off by $8.466 billion. Change just one input to see which cell fails. **Correct** selects both 2024 cells and their difference.

## What the model actually returned

The **Math error** example replays the first of two local runs. We gave Qwen2.5 1.5B the full extracted text of page 2, asked for the same calculation for each year, and passed the resulting numbers to `DocContext.verify` with the expected page, units, year, row labels and formula supplied by the caller.

| Requested year | Returned assets | Returned inventories | Returned total | Check |
| --- | ---: | ---: | ---: | --- |
| 2024 | 152,987 | 7,286 | 143,566 | Both cells match. `FORMULA_MISMATCH` |
| 2023 | 152,987 | 143,566 | 119,421 | Assets from the wrong year, assets used as inventories. `PERIOD_MISMATCH` and `ROW_LABEL_MISMATCH` |

For 2023 the verifier also reports `FORMULA_OPERAND_UNBOUND`. It cannot certify a calculation with unsupported inputs. The 2023 response is available in the log only, since the inventory selector offers actual inventory cells.

[Raw responses and prompt](../benchmarks/apple-reader.json) · [Runner](../examples/check_balance_sheet.py) · [Evidence records](../playground/evidence.json)

These are two observations on a single table. They say nothing about general model accuracy, retrieval quality, or performance on scanned PDFs. The playground checks a specified formula. The user still chooses which rows and operation answer the question.

## Reproduce the checks

Use a checkout of this repository with Python 3.10+ for the split-date header fix. The released v0.12.0 could leave the period unbound on this table. Run from the repository root in a virtual environment.

```sh
python -m pip install -e . "pypdfium2==5.12.1"
curl -fL https://www.apple.com/newsroom/pdfs/fy2024-q4/FY24_Q4_Consolidated_Financial_Statements.pdf -o apple.pdf
python examples/check_balance_sheet.py apple.pdf > checks.json
diff -u playground/evidence.json checks.json
```

The script checks the PDF's SHA-256 before reading it. It evaluates all four combinations of values for each requested year, plus an off-by-one check for each correct pair. The line anchors refer to extracted text. For this layout the parser requires distinct years, valid dates below the balance sheet title and unit caption, and a matching row width. It abstains on ambiguous repeated dates.

To repeat the optional model calls with a local Ollama server running, use the following commands.

```sh
ollama pull qwen2.5:1.5b
python examples/check_balance_sheet.py apple.pdf --ollama > reader.json
```

The recorded run used Ollama 0.15.5, model ID `65ec06548149`, temperature 0 and seed 42. The runner appends the extracted page to the prompt for each year. Model tags, inference backends and generated results can change.

## What runs in the browser

The static site reads the four 2024 cases from the generated records. JavaScript checks your edited integer total and shows the corresponding cells on a fixed excerpt of Apple's PDF. The overlay positions are specific to this image. The browser accepts no uploads, runs no language model and sends no entered values to a backend.

To preview locally, run `python -m http.server 8000 --bind 127.0.0.1 --directory playground` and open [localhost](http://127.0.0.1:8000/). To check another document, see the [Python guide](../README.md#python).
