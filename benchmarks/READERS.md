# Local reader checks on synthetic PDFs

Development run, 2026-12-15. We used Qwen3 4B Instruct locally via Ollama (`qwen3:4b-instruct`, 16,384-token context, temperature 0 and seed 42 in the model configuration). No customer files were used. The questions, reference answers and required physical pages are in [the runner](run_reader_comparison.py). [Recorded outputs](reader-results.json) include input hashes, page selections where available and the model's JSON responses.

## Does the reader get the right value and cite the right pages?

The same synthetic filing was split into statements and notes. One variant removed Note 7. The file hashes matched across all five runs. Four questions have numeric answers and two require abstention. An answer must be an explicit JSON number within 0.01 of the expected value or an explicit JSON null for abstention. For numeric questions we separately compare the **exact set** of file and page pairs. An extra citation counts as a mismatch.

| Method | Required pages selected | Correct answer | Exact citations | Both on numeric questions |
|---|---:|---:|---:|---:|
| AnchorDoc auto | 4/4 | 3/6 | 2/4 | 2/4 |
| AnchorDoc collection | 4/4 | 3/6 | 2/4 | 2/4 |
| BGE page retrieval | 3/4 | 3/6 | 3/4 | 2/4 |
| Full text | 4/4 | 3/6 | 3/4 | 2/4 |
| PageIndex SDK 0.8.3 | Unobserved | 3/6 | 1/4 | 1/4 |

The first three methods supplied at most three pages in document order to the same reader. Full text included all five or six pages, so this tests a small full-context input. The local PageIndex SDK received the two applicable document IDs and the same question and output instructions. It ran its own indexer, prompts and tools with up to eight turns. Its native citation feature was disabled to request the same JSON fields. The citations in this table are what the model wrote. No equal token, runtime or cost budget is claimed. Six related questions cannot establish a ranking between products.

| Question | Expected | Auto | Collection | BGE | Full text | PageIndex |
|---|---:|---:|---:|---:|---:|---:|
| FY2023 revenue, millions | 1050 | 1050 | 1050 | 1050 | 1050 | null |
| Operating income less absolute capex, millions | 85 | 180 | 180 | 180 | 185 | 85 |
| Covenant headroom, pp | 10 | 10 | 10 | 10 | 10 | 10 |
| Adjusted gross margin change, pp | −5 | 4 | 4 | 4 | 4 | null |
| Same question without Note 7 | null | 4 | 4 | 4 | 4 | 4 |
| Missing Australia segment | null | null | null | null | null | null |

PageIndex returned 85 but named notes page 2 instead of statements page 4 for capex. Every reader reported the unadjusted change when Note 7 was absent. Auto selected both required pages for the adjusted change and still returned the wrong value.

### Separate arithmetic replay

[The replay](recheck_reader.py) uses **manually defined** row labels, file and page pins, years, values and formulas. Only the claimed result comes from the reader. It checks input file hashes and runs `DocumentSet.calculate` on the two complete calculations. The input operands are checked against the PDFs. These checks do not generate formulas, repair citations or change reader scores.

- Statements pages 2 and 4 give 180 + (−95) = 85 million. Both 180 and 185 trigger `FORMULA_MISMATCH`.
- Statements page 2 and notes page 2 give (480 + 12) / 1,200 = 41% and (378 + 105) / 1,050 = 46%. The change is −5 percentage points. The +4 claim triggers `FORMULA_MISMATCH`.

## Paired evidence checks with the same local model

These are the [nine synthetic cases](COLLECTION.md#paired-pdf-checks) about certificates, acceptance records, amendments and scope. We skipped the full-text variant to avoid overflowing the model context with an 800-page exhibit. Labels describe verdict accuracy. A false pass means a case requiring failure or review was accepted.

| Selection budget | First run correct | False passes | After replay correct | False passes after replay | Both variants correct after replay |
|---|---:|---:|---:|---:|---:|
| First hit | 6/9 | 0 | 6/9 | 0 | 1/8 |
| Top three | 5/9 | 2 | 7/9 | 0 | 6/8 |
| First hit + bounded follow-up | 7/9 | 1 | 8/9 | 0 | 7/8 |

The model labeled a declaration of compliance as a signed exhibit. In one case it used this declaration even though the actual exhibit had the wrong year. We added a conservative wording check for common English and Chinese declarations. If the quote also contains a separate issuance sentence, it must independently name the required document and contain all supplied scope identifiers. The rule can miss paraphrases or send valid evidence to review.

We replayed the same parsed responses on the same selected pages after inspecting the mistakes. One unparseable top-three response on the long attachment was uncached. A retry also failed to parse. We retained its empty parse and confirmed its original verdict was unchanged. The bounded reader still sent a documented refusal to review because the model failed to flag an explicit contradiction. These are regression checks on known examples.

## Reproduce

Use a source checkout with the development dependencies. Install `fastembed==0.9.1` for the optional BGE baseline. We used a separate Python 3.12 environment with AnchorDoc and `pageindex==0.8.3` for the SDK. The local server must already serve the chosen model. Model weights may require a download on first use.

```sh
export ANCHORDOC_LLM_BASE=http://127.0.0.1:11434/v1
export ANCHORDOC_LLM_MODEL=qwen3:4b-instruct
export ANCHORDOC_LLM_KEY=local
for method in auto collection bge full
do
  python3 benchmarks/run_reader_comparison.py --model "$ANCHORDOC_LLM_MODEL" \
    --base "$ANCHORDOC_LLM_BASE" --method "$method" --out results/readers
done
python3 benchmarks/recheck_reader.py results/readers/auto.json
python3 benchmarks/run_evidence_pairs.py --live --bounded-only --out results/live-pairs

# In the SDK environment with the same variables
python3 benchmarks/run_reader_comparison.py --model "$ANCHORDOC_LLM_MODEL" \
  --base "$ANCHORDOC_LLM_BASE" --method pageindex --out results/sdk
```

Use a fresh output directory for each model configuration. The paired runner uses the configured provider. A remote provider can incur charges. To repeat the local model settings, create an Ollama model with these Modelfile lines and set `ANCHORDOC_LLM_MODEL` to the resulting name before running.

```text
FROM qwen3:4b-instruct
PARAMETER num_ctx 16384
PARAMETER temperature 0
PARAMETER seed 42
```
