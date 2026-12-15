# Cross-file retrieval and paired evidence experiments

Development snapshot, 2026-12-15. These measure two different tasks. Neither run used a model API.

## Retrieval across the FinanceBench collection

The local FinanceBench distribution contained 150 questions, 84 PDFs and 12,013 physical pages. All PDFs are candidates for every question. Search receives the question text and the indexed collection including its filenames. The evaluator alone reads the gold document and zero-based evidence page numbers. Every reference must match the document and its 1-based physical page. Results are counts of questions in the first five hits.

| Method | Correct file | At least one gold page | All gold pages | All gold on multi-page subset |
|---|---:|---:|---:|---:|
| Page BM25 | 62/150 | 15/150 | 15/150 | 0/35 |
| Page BM25 + page cards | 51/150 | 18/150 | 14/150 | 0/35 |
| Page BM25 + ID bonus | 136/150 | 49/150 | **41/150** | 1/35 |
| Page BM25 + page cards + ID bonus | 134/150 | **53/150** | 39/150 | 2/35 |

The ID bonus rewards a document identifier fragment matching a query phrase and years occurring in the question. The cards include headings, structural cues and the document ID as a section root. Filename conventions strongly affect this experiment. The two ID-boosted runs both found every page for 33 questions. Cards gained six questions and lost eight. Full evidence coverage remains poor on multi-page questions.

This is a retrieval-only extension of FinanceBench. Earlier single-filing tests were given the target PDF. Here the candidate pool is the entire collection. We did not run the subsequent model reader, evaluate generated answers or measure a production workload.

Use a local FinanceBench directory containing `financebench_merged.jsonl` and `financebench_pdfs/<doc_name>.pdf`. The runner emits the evidence page IDs and predictions for each question, without copying the source documents.

```sh
python3 benchmarks/run_collection_retrieval.py --data data --out results/collection.json
```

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

The optional `--live` switch sends synthetic prompts to the configured provider, may incur charges and records usage and cache statistics per case. Use a separate output directory for each run. A live model comparison against dense retrieval and official PageIndex remains open. See [manifest format and boundaries](../docs/multi-document.md).
