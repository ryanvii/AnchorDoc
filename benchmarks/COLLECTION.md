# Cross-file retrieval and paired evidence experiments

Development snapshot, 2026-12-15. This page covers page selection and deterministic fixture checks. For the local model, see [reader accuracy, citations and paired checks](READERS.md).

## Retrieval across the FinanceBench collection

The local FinanceBench distribution contained 150 questions, 84 PDFs and 12,013 physical pages. All PDFs are candidates for every question. Search receives the question text and the indexed collection including its filenames. The evaluator alone reads the gold document and zero-based evidence page numbers. Every reference must match the document and its 1-based physical page. Results are counts of questions in the first five hits.

| Method | Correct file | At least one gold page | All gold pages | All gold on multi-page subset |
|---|---:|---:|---:|---:|
| Page BM25 | 62/150 | 15/150 | 15/150 | 0/35 |
| BGE small English v1.5, one vector per page | 122/150 | 52/150 | 42/150 | 3/35 |
| Page BM25 + page cards | 53/150 | 20/150 | 16/150 | 0/35 |
| Page BM25 + ID bonus | 136/150 | 49/150 | 41/150 | 1/35 |
| Page BM25 + page cards + ID bonus (`collection`) | 134/150 | 55/150 | 41/150 | 2/35 |
| Filing and statement routing (`auto`) | 141/150 | 100/150 | 98/150 | 28/35 |

With embedded PDF bookmarks enabled, auto covered all gold pages on 98 questions, up from 97 at `51ff847`. It recovered the missing page for question 00606 and retained all previous complete hits. The multi-page count stayed at 28/35. The BGE baseline is unchanged and was not rerun.

The ID bonus rewards a document identifier fragment matching a query phrase and years occurring in the question. The cards include headings, structural cues and the document ID as a section root. Auto uses the same lexical scores, prioritizes named filings using issuer and period cues, and looks for complementary income, balance sheet and cash flow pages. A continuation with the same heading can occupy another slot. No gold document ID enters the search.

**Development set.** We examined failures on these same questions when designing the routing rules. Filename conventions and English statement layouts strongly affect this result. The gain is an in-sample observation. Test on other issuers and differently named files before relying on these counts. The collection and auto runs agreed on 38 complete recoveries. Auto recovered 60 additional questions and lost three. The table below lists all three regressions, with physical pages from the correct document only.

| Question ID suffix | File | Required | Returned from that file |
|---|---|---:|---|
| 01930 | AMCOR_2023Q4_EARNINGS | 10 | 3 |
| 00724 | Pfizer_2023Q2_10Q | 38 | 8, 49, 37, 13, 46 |
| 00299 | JPMORGAN_2021Q1_10Q | 19 | 79, 160, 18, 28, 170 |

This is a retrieval-only extension of FinanceBench. Earlier single-filing tests were given the target PDF. Here the candidate pool is the entire collection. We did not run the subsequent model reader, evaluate generated answers or measure a production workload.

Use a local FinanceBench directory containing `financebench_merged.jsonl` and `financebench_pdfs/<doc_name>.pdf`. The runner emits the evidence page IDs and predictions for each question, without copying the source documents.

```sh
python3 benchmarks/run_collection_retrieval.py --data data --out results/collection.json
python3 benchmarks/run_collection_retrieval.py --data data --auto-only --out results/auto.json
python3 benchmarks/run_collection_retrieval.py --data data --dense-cache results/vectors --out results/bge.json
```

The optional dense run uses FastEmbed 0.9.1 with `BAAI/bge-small-en-v1.5`. It embeds each complete page string once with the encoder's default truncation, ranks by cosine similarity, and uses no document ID bonus, chunk overlap or reranker. The weights may require a download. Compare this baseline with plain page BM25 for text-only inputs. Auto also benefits from metadata and financial statement cues. A different chunking policy, metadata filter or reranker could change the results. All runs used the same 150 question IDs, documents and gold pages.

## Paired PDF checks

```sh
python3 benchmarks/run_evidence_pairs.py --out results/pairs
```

Nine distinct synthetic cases form eight overlapping pairs. The complete example is shared across multiple comparisons. The checks cover missing material, entity, year, product, a text-only response, a replacement clause, an explicit contradiction and a receipt moved to exhibit page 800. The fixture reader recognizes fixed text prefixes. The PDFs, search results, quote binding, scope checks and decision rules are processed by the actual implementation.

| Selection budget | Correct cases | Both variants correct | Pages presented | Estimated evidence text tokens |
|---|---:|---:|---:|---:|
| First page ranked | 6/9 | 1/8 | 9 | 351 |
| Up to three matching pages | 8/9 | 7/8 | 15 | 455 |
| First page plus up to two targeted pages | 9/9 | 8/8 | 16 | 470 |
| All evidence pages | 9/9 | 8/8 | 835 | 4,606 |

All four had zero false passes on these fixtures. The top-three run left the explicit contradiction unresolved. The extra query found it by using a synonym for the proof. Non-matching pages are excluded from ranked results. The all-pages count is dominated by one long synthetic attachment. Token estimates count evidence text only, excluding instructions and completions. They cannot be used as billing or accuracy estimates for an LLM.

The optional `--live` switch sends synthetic prompts to the configured provider, may incur charges and records usage and cache statistics per case. Add `--bounded-only` to skip full text. Use a separate output directory for each run. See the [manifest format and boundaries](../docs/multi-document.md).
