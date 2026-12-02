# AnchorDoc Official Public Benchmark Leaderboard

All evaluations below use the **exact same base model (`deepseek-v4-flash`, `temperature=0`)**, **Apache-2.0 `pypdfium2`** PDF parsing, deterministic SHA256 disk caching, and **zero domain-specific hardcoding** inside `anchordoc/`.

---

## Executive Summary Across 3 Modalities (401 Official Benchmark Questions)

| Benchmark | Corpus & Modality | Strongest Baselines | AnchorDoc `v0.5` | **AnchorDoc `v0.6`** | Key `v0.6` Gain |
|---|---|---|---|---|---|
| **FinanceBench** (Full 150/150) | 84 SEC PDFs (**12,013 pages**, dense tables + math) | Chunk-BM25: `33.3%` E2E<br/>Dense BGE RAG: `39.3%` E2E (`47.6s/PDF` embed) | Hit@5 `84.7%` · AllGold@5 `81.3%`<br/>E2E `78.7%` (`metrics` `90.0%`)<br/>`14,150` tok/q | Hit@5 **`93.3%`** · AllGold@5 **`89.3%`**<br/>E2E **`85.3%`** (`metrics` **`96.0%`**)<br/>**`10,780` tok/q** | **+8.6pp Hit@5 · +6.6pp E2E · -23.8% tokens** (0 indexing LLM calls, `0.33s/PDF`, **2.17× Dense BGE E2E**) |
| **MMLongBench-Doc** (NeurIPS 2024, 101q) | 7 non-financial multimodal PDFs (170p, 3 pure-image slide decks + charts + 36 unanswerables) | ChunkRAG: `44.6%` Hit@5 · `36.6%` E2E · `0.0%` Chart/Fig | ReadHit `87.7%` · Overall `52.5%`<br/>Chart/Fig `24.2%` · Text/Tbl `53.1%`<br/>Unans `77.8%` · `9,603` tok/q | ReadHit **`93.8%`** · Overall **`67.3%`**<br/>Chart/Fig **`48.5%`** · Text/Tbl **`68.8%`**<br/>Unans **`83.3%`** · **`8,669` tok/q** | **+14.8pp Overall · 2.0× Chart/Fig (+24.3pp) · -5.5pp Hallucination · -9.7% tokens** |
| **ContractNLI-Long** (EMNLP, N=150) | 150 long legal NDAs (`>= 10k` chars, balanced 50/50/50) | Long-Context Direct: F1 `78.0%` · HiConf `78.5%` · FER `16.0%` · `3,233` tok | Acc/F1 `78.0% / 78.1%`<br/>FER `14.0%` · HiConf `80.3%`<br/>`2,420` tok/q | Acc/F1 **`81.3% / 81.3%`**<br/>FER **`10.0%`** · HiConf **`83.3%`**<br/>`3,173` tok/q | **+3.3pp Acc/F1 · -4.0pp False-Pass Rate** (-6.0pp lower FER than stuffing full contract) |

---

## 1. FinanceBench — Full 150 / 150 Head-to-Head vs Dense Vector RAG & Hybrid RAG (84 SEC PDFs, 12,013 Pages)

- **Reproduce**:
  - `python3 benchmarks/run_financebench_full.py --limit 150 --backend pypdfium2`
  - `python3 benchmarks/run_competitive_comparison.py`

### 1.1 Retrieval & End-to-End Comparison (ALL 150 / 150 Official Questions)

| Method (Same Base Model: `deepseek-v4-flash`) | Indexing Time (84 PDFs) | Indexing LLM Calls | Hit@1 | Hit@3 | Hit@5 | **AllGold@5** | MRR@10 | **E2E Acc** | Avg Prompt Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `Chunk-BM25` (flat 1000ch) | 26.7s | 0 | 18.7% | 29.3% | 35.3% | 32.0% | 0.2613 | 33.3% | 1,313 |
| `Dense-Chunk-BGE` (`BAAI/bge-small-en-v1.5` ONNX) | 4,000.2s (`47.6s/PDF`) | 0 (neural embed) | 31.3% | — | 58.0% | 48.7% | 0.4306 | 39.3% | ~1,400 |
| `Dense-Page-BGE` (`BAAI/bge-small-en-v1.5` ONNX) | 4,000.2s | 0 (neural embed) | 26.0% | — | 56.0% | 48.7% | 0.3946 | — | — |
| `Hybrid-BGE+BM25` (RRF) | 4,000.2s | 0 (neural embed) | 28.0% | — | 54.7% | 44.0% | 0.4022 | — | — |
| `AnchorDoc v0.5` (`AnchorMap + G7 + C3 + B42`) | 26.7s (`0.32s/PDF`) | 0 | 71.3% | 83.3% | 84.7% | 81.3% | 0.7719 | 78.7% | 14,150 |
| **`AnchorDoc v0.6` (`Query-Aware Locator + Authoritative Calc`)** | **27.6s (`0.33s/PDF`)** | **0** | **71.3%** | **89.3%** | **93.3%** | **89.3%** | **0.8008** | **85.3%** | **10,780 (-23.8%)** |

> **Cost-Amortization Transparency**: AnchorDoc eliminates upfront indexing cost (`0` indexing LLM calls, `0.33s/PDF`), shifting retrieval reasoning to query time (`~10.8k` total prompt tokens and `4.15` LLM calls per question in `v0.6`, down from `14.15k` tokens and `5.35` calls in `v0.5`). Compared to upfront LLM tree indexing (~`33k` indexing tokens/PDF), AnchorDoc is especially cost-effective for ad-hoc, compliance, and due-diligence workloads where each long document receives 1–5 high-stakes queries and requires verifiable page-level provenance.

### 1.2 Upfront Indexing Cost vs PageIndex-Style LLM Tree Indexing (8 SEC 10-Ks, 1,814 Pages, 39 Questions)

| Method (Same Model: `deepseek-v4-flash`) | Indexing Sec / PDF | **Indexing Calls / PDF** | **Indexing Tokens / PDF** | Hit@5 | **AllGold@5** | **E2E Acc** |
|---|---:|---:|---:|---:|---:|---:|
| `LLM-Tree-Index` (PageIndex-style 12-page windows)* | 11.39s | 19.2 | 32,972 | 46.2% | 43.6% | 35.9% |
| **`AnchorDoc v0.5` (`Zero-LLM AnchorMap`)** | **0.125s (91× faster)** | **0** | **0** | **74.4%** | **71.8%** | **79.5%** |

*\*`LLM-Tree-Index` is a faithful open-source implementation of PageIndex-style upfront LLM hierarchical tree indexing (12-page windows) + single-shot tree reasoning search on the exact same `deepseek-v4-flash` model, measuring apples-to-apples indexing overhead vs Zero-LLM AnchorMap (not VectifyAI's commercial GPT-4o cloud service).*

### Numeric claim check with the official PageIndex SDK

Page 2 of the three-page synthetic filing prints FY2025 total revenue of **1,420** beside FY2024 total revenue of **1,421**, in millions of USD. Each system checked three claims about FY2025 against this file. [Sample PDF](numeric-spot-check/filing.pdf)

| Claimed FY2025 revenue | AnchorDoc before the fix (`f86fd4e`) | AnchorDoc after the fix (`42f8bc8`) | PageIndex SDK 0.8.3 + Qwen3 4B Instruct |
|---|---|---|---|
| 1,420 | Verified | Verified at page 2, line 5 | Supported, citing page 2 |
| 1,421 | Verified in error | Failed with `PERIOD_MISMATCH`. The value belongs to FY2024. | Contradicted, identifying FY2024 as the source |
| 1,422 | Verified in error | Failed with `OPERAND_NOT_FOUND` | Contradicted, citing the printed FY2025 value |

Both AnchorDoc revisions ranked page 2 first for the same query. The verifier received the top-ranked page and a structured operand specifying the row, year, unit and claimed value. PageIndex indexed the same PDF locally and received a natural-language claim asking for the page, row and values under each year. Each question started a fresh chat. PageIndex returned the same verdicts on a second pass in reverse order. Its two passes cover three distinct claims. This spot check measures adjacent-column and unsupported-value errors on one table. [Original AnchorDoc output](numeric-spot-check/anchor-old.json) · [Updated AnchorDoc output](numeric-spot-check/anchor-pr.json) · [PageIndex prompts, configuration and answers](numeric-spot-check/pageindex.json)

### 1.3 Full 150-Question Ablation Study

| Configuration | Hit@1 | Hit@3 | Hit@5 | **AllGold@5** | MRR@10 | Avg Calls / Prompt Tokens |
|---|---:|---:|---:|---:|---:|---:|
| `1. Chunk-BM25` | 18.7% | 29.3% | 35.3% | 32.0% | 0.2613 | 0 / 0 (retrieval) |
| `2. PageCard-RRF` (zero-LLM) | 16.7% | 33.3% | 42.7% | 35.3% | 0.2685 | 0 / 0 (retrieval) |
| `3. v0.5 w/o AnchorMap` (`C3 + B42`) | 62.0% | 72.7% | 73.3% | 63.3% | 0.6736 | 3.36 / 5,355 (retrieval) |
| `4. v0.5 Full` (`AnchorMap + G7 + Triage/Rerank + B42`) | 71.3% | 83.3% | 84.7% | 81.3% | 0.7719 | 5.35 / 14,150 (total) |
| **`5. v0.6 Full` (`Query-Aware Locator + Soft TOC + Cond. B42`)** | **71.3%** | **89.3%** | **93.3%** | **89.3%** | **0.8008** | **4.15 / 10,780 (total, -23.8%)** |

### 1.4 Breakdown by Official FinanceBench Category (50 / 50 / 50)

| Category | Count | `v0.5` Hit@5 → **`v0.6` Hit@5** | `v0.5` AllGold@5 → **`v0.6` AllGold@5** | ChunkRAG E2E | `v0.5` E2E → **`v0.6` E2E** |
|---|---:|---:|---:|---:|---:|
| **`metrics-generated`** (Hard Numerical Statements) | 50 | 100.0% → **100.0%** | 100.0% → **100.0%** | 20.0% | 90.0% → **96.0%** (48/50) |
| **`novel-generated`** (Cross-Page Fact Verification) | 50 | 76.0% → **90.0%** (+14pp) | 72.0% → **86.0%** (+14pp) | 48.0% | 76.0% → **82.0%** (+6pp) |
| **`domain-relevant`** (Qualitative Financial Analysis) | 50 | 78.0% → **90.0%** (+12pp) | 72.0% → **82.0%** (+10pp) | 32.0% | 70.0% → **78.0%** (+8pp) |

---

## 2. MMLongBench-Doc (NeurIPS 2024) — Non-Financial Multimodal PDFs (101 Questions, 7 PDFs, 170 Pages)

- **Selective Indexing Efficiency**: `SelectiveVisionIndexer` automatically skipped **78 / 170** text-rich digital pages (`0` indexing LLM calls) and indexed **only the 92 / 170** low-text/rasterized visual pages.
- **Read-Pages Retrieval (Answerable, n = 65)**: Reporting hit rate on the exact pages rendered into the multimodal reader — `v0.5` rendered top-4 (`87.7%` Hit@4, `75.4%` AllGold@4); `v0.6` renders all top-5 with printed-page label resolution (`93.8%` Hit@5, **`86.2%` AllGold@5**, **+10.8pp**).

| Method (Same Multimodal Model: `deepseek-v4-flash`) | **Overall Acc** | **Answerable (n=65)** | **Text / Table (n=32)** | **Chart / Figure (n=33)** | **Unans Abstain (n=36)** | Halluc on Unans (↓) | Avg Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ChunkRAG-TextOnly` | 36.6% | 10.8% | 21.9% | 0.0% | 83.3%* | 16.7% | 801 |
| `AnchorDoc-TextOnly` | 32.7% | 20.0% | 37.5% | 3.0% | 55.6% | 44.4% | 7,301 |
| `AnchorDoc v0.3` (Vision QA only, no Selective VisionCard) | 41.6% | 29.2% | 46.9% | 12.1% | 58.3% | 41.7% | — |
| `AnchorDoc v0.5` (`SelectiveVisionCard + AbsenceGate`) | 52.5% | 38.5% | 53.1% | 24.2% | 77.8% | 22.2% | 9,603 |
| **`AnchorDoc v0.6` (`Tri-State Gate + 2×2 High-Res Zoom + Reasoning-First`)** | **67.3%** | **58.5%** | **68.8%** | **48.5%** | **83.3%** | **16.7%** | **8,669 (-9.7%)** |

*\*`ChunkRAG-TextOnly` abstains trivially on most questions (only 10.8% answerable accuracy).*

---

## 3. ContractNLI-Long — Long Legal Contract Compliance Auditing (N = 150, >= 10,000 Chars)

| Method (Same Model: `deepseek-v4-flash`) | Accuracy | Macro-F1 | False-Pass Rate (↓) | Severe Flip (`C->E`) | High-Conf Cov / Acc / FER | Avg Prompt Tokens |
|---|---:|---:|---:|---:|---:|---:|
| `ChunkRAG-Direct` (800-char chunks) | 74.7% | 74.9% | 11.0% | 5 | 82.0% / 81.3% / 13.1% | 734 |
| `LongContext-Direct` (Full Contract Stuffed) | 78.0% | 78.0% | 16.0% | 7 | 99.3% / 78.5% / 16.2% | 3,233 |
| `AnchorDoc v0.5` (`SpanCard + B42 + QuoteGate`) | 78.0% | 78.1% | 14.0% | 6 | 94.7% / 80.3% / 14.7% | 2,420 |
| **`AnchorDoc v0.6` (`SpanCard Fix + Two-Stage Logic NLI`)** | **81.3%** | **81.3%** | **10.0%** | **7** | **80.0% / 83.3% / 13.3%** | **3,173** |

> **Honest Grounding & Auditability Note**: Every `v0.6` runner persists full `per_item` JSON traces (`results/*_v06.json`), and `AuditVerdict.meta` records structured falsifiability signals (`operand_grounded`, `grounding` level `text_verified | vision_card_supported | vlm_attested`, `composition`, and `nli_path`).


---

## 4. `v0.7.0` Updates — Adaptive 3-Tier Router, Unseen Blind Tests & Persistent `BundleStore`

### 4.1 Strictly Unseen Blind Generalization Tests (Locked Held-Out Splits, Same `deepseek-v4-flash`, `temp=0`)

| Blind Test Split (100% Disjoint Docs) | Baseline | `AnchorDoc v0.6` (`navigate`) | **`AnchorDoc v0.7` (`route=auto`)** | Takeaway |
|---|---|---:|---:|---|
| **MMLongBench-Doc Blind** (10 unseen PDFs, **492 pages**, 91q incl. 52 Chart/Fig) | ChunkRAG: `30.8%` Overall · `1.9%` Chart/Fig | Hit@5 **`91.0%`** · Overall **`50.5%`** · **Chart/Fig `50.0%`** · Text/Tbl `53.3%` · Unans `50.0%` | *(locked after 1st evaluation)* | Zero overfitting on Chart/Fig (`50.0%` on 52 unseen charts across 492p!); exposed unanswerable calibration gap on 50–100p unseen PDFs |
| **ContractNLI-Long Blind** (`subset=dev`, 34 unseen NDAs, 150q 50/50/50) | LongContext: `83.3%` Acc · `17.0%` FER · `3,261` tok | `78.0%` Acc · `77.9%` F1 · `~3.0` calls/q | **`79.3%` Acc · `79.5%` F1 · `1.77` calls/q (-41%)** | Adaptive `read_all` (92/150 items) maintains statistical accuracy parity (within ±3.3pp SE) while cutting LLM calls by 41% |

*Note: On `read_all` items, all physical pages are delivered directly to the reader (full-document coverage rather than retrieval Hit@5).*

### 4.2 `v0.7.0` Paired Dev Benchmarks & Regression Gates (`deepseek-v4-flash`, `temp=0`)

- **FinanceBench 150 Offline Regression Gate (`ANCHORDOC_OFFLINE=1 --route navigate`)**: **0 cache misses**, byte-for-byte identical **`93.3%` Hit@5 / `89.3%` AllGold@5 / `85.3%` E2E (`96.0%` metrics)**; `--route auto` scores `84.7%` E2E (within pre-registered `-1.5pp` non-inferiority margin).
- **MMLongBench-Doc 101q (`--route auto` → `full_pool`, skips `nav`)**: Overall **`68.3%`** (`+1.0pp` over `v0.6`), **Chart/Figure `54.5%`** (`+6.0pp` over `v0.6`, **2.25×** `v0.5`), Text/Table `65.6%`, Unanswerable Abstain **`83.3%`** (`Halluc 16.7%`).

### 4.3 Real `BundleStore` Cold-vs-Warm Reload Benchmark (`python3 benchmarks/run_amortization.py`)

| Corpus | Pages | Cold PDF Parse + SQLite Save | **Warm `BundleStore` Reload** | Speedup | Store Size |
|---|---:|---:|---:|---:|---:|
| **FinanceBench (84 SEC PDFs)** | 12,013 | 22.126s | **0.330s (`3.9 ms/PDF`)** | **67.1×** | 50.8 MB |
| **MMLongBench (7 multimodal PDFs)** | 170 | 0.138s | **0.011s (`1.6 ms/PDF`)** | **13.1×** | 472 KB |


---

## 5. Cross-Model Verification on Official `DeepSeek-V4.1-Flash` (`v0.7.1 --route auto`) & T6 Provenance Audit

All 401 official questions re-evaluated cleanly on the independent official DeepSeek multimodal API (`https://api.deepseek.com/v1`, model `deepseek-flash` / `DeepSeek-V4.1-Flash`, `temperature=0`, fresh cache):

| Benchmark (`DeepSeek-V4.1-Flash`, `v0.7.1 --route auto`) | Baseline (Same Model) | **AnchorDoc `v0.7.1`** | 95% Bootstrap CI / Audit Provenance |
|---|---|---|---|
| **FinanceBench** (Full 150/150, 84 SEC PDFs) | Chunk-BM25: `33.3%` E2E (`[26.0, 40.7]`) | Hit@5 **`92.0%`** · AllGold@5 **`88.7%`** · E2E **`82.7%`** (`metrics` **`92.0%`**, `domain` **`80.0%`**) · `3.87` calls/q | `[76.7, 88.7]`, McNemar $p = 2.04 \times 10^{-20}$; QuoteVerified **`99.3%`**, OperandsGrounded **`100.0%` (101/101)** |
| **MMLongBench-Doc** (101q, 7 multimodal PDFs) | ChunkRAG: `37.6%` E2E · `0.0%` Chart/Fig | Hit@5 **`93.8%`** · Overall **`62.4%`** · **Chart/Fig `45.5%`** · Text/Tbl **`65.6%`** · Unans `75.0%` · `3.00` calls/q | `[52.5, 71.3]`; Honest Grounding Calibration: `text_verified` **`77.8%`** > `vision_card` **`60.7%`** > `vlm_attested` **`41.4%`** |
| **ContractNLI-Long** (150q, balanced 50/50/50) | LongContext: `77.3%` Acc · `15.0%` FER · `77.9%` HiConf | Acc **`77.3%`** · Macro-F1 **`77.4%`** · **FER `12.0%` (-3.0pp)** · **HiConfAcc `83.0%` (+5.1pp)** | `[70.7, 84.0]`, McNemar $p = 1.0$; QuoteVerified **`88.0%`** |

*Reproduce statistics & bootstrap 95% CIs: `python3 benchmarks/compute_paper_stats.py`.*

---

## 6. `v0.8.0` Ecosystem & Credibility Benchmarks (`DeepSeek-V4.1-Flash`, `temp=0`)

### 6.1 MCP Agent Head-to-Head: Native Full-PDF Stuffing vs Same Agent + AnchorDoc Zero-LLM MCP

Controlled comparison on **15 stratified FinanceBench SEC 10-K/10-Q filings** (5 `metrics`, 5 `novel`, 5 `domain`; avg **144.7 pages/PDF**) using the **exact same base model (`DeepSeek-V4.1-Flash`, `temperature=0`)** and the exact same `judge_answer` evaluator (`benchmarks/run_mcp_agent_benchmark.py`):

| Same Agent (`DeepSeek-V4.1-Flash`, `temp=0`) | E2E Acc | Metrics (5q) | Novel (5q) | Domain (5q) | Quote Verified | Avg Prompt Tokens | Uncached (Newly Billed) Input Tokens | Avg Tools / Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Native Full-PDF Stuffing** *(450k-char ≈ 128k-tok cap)* | `60.0%` (9/15) | `80.0%` | `60.0%` | `40.0%` | `53.3%` | `90,824` | `72,827` | `0` tools · `5.42s` |
| **⚓ Same Agent + AnchorDoc Zero-LLM MCP** *(`0` server LLM calls)* | **`86.7%`** (13/15, **`+26.7pp`**) | **`100.0%`** | **`100.0%`** | **`60.0%`** | **`100.0%`** (15/15) | **`28,188`** (**`-69.0%`**) | **`5,430`** (**`-92.5%`**, **`13.4×` lower**) | `6.27` tools · `10.36s` |

*Honesty note*: 7 of 15 massive filings exceeded the 450k-char (~100k-tok) single-shot cap in Native Full-PDF; on the **8 completely untruncated filings** (`100%` of pages inside Native Full-PDF's prompt), AnchorDoc MCP still outperforms Native Full-PDF **`87.5%` (7/8) vs `50.0%` (4/8)** (`+37.5pp`) due to eliminating long-context attention decay ("context rot"), while achieving **`80.7%`** multi-turn KV prefix cache reuse (`22,758 / 28,188` tok).

### 6.2 T7 3-Run Live Variance, Prefix-Stable `nav` KV Caching & Offline Replay (`benchmarks/run_variance_t7.py`)

Evaluated across **30 FinanceBench questions spanning 5 multi-question SEC 10-K filings** (`AMCOR`, `AMD`, `AMERICANEXPRESS`, `BOEING`, `PEPSICO`), ordered by document to exercise `v0.8.0`'s prefix-stable `anchordoc_nav` prompt (`Printed TOC + AnchorMap` before `Query`):

| Run Mode (`DeepSeek-V4.1-Flash`, `--route auto`) | E2E Acc | Hit@5 | AllGold@5 | Quote Verified | Avg Prompt Tok | Real Server Prefix Cache Hit | Avg Calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| Live Run 1 (cold KV) | `83.33%` | `86.7%` | `83.3%` | `100.0%` | `10,751` | `43.7%` (`4,698` tok) | `4.17` |
| Live Run 2 (warm KV) | `90.00%` | `83.3%` | `80.0%` | `100.0%` | `10,745` | `55.3%` (`5,939` tok) | `4.10` |
| Live Run 3 (warm KV) | `83.33%` | `83.3%` | `80.0%` | `100.0%` | `10,655` | `65.1%` (`6,933` tok) | `4.10` |
| **Live 3-Run Mean ± SD** | **`85.55% ± 3.85%`** | **`84.43% ± 1.96%`** | **`81.10% ± 1.91%`** | **`100.00% ± 0.00%`** | **`10,717 ± 54`** | **`54.7% ± 10.7%`** | **`4.12 ± 0.04`** |
| **Offline SHA Replay (3×)** | **`83.33% ± 0.00%`** | **`86.70% ± 0.00%`** | **`83.30% ± 0.00%`** | **`100.00% ± 0.00%`** | `10,704` | *(local SHA replay, `1.24s` steady-state)* | `4.13` |

### 6.3 Negative Ablation — Why Unconditional Text-Side Local Abstention Hurts Visual PDFs

Testing unconditional `MM_DUAL_CHANNEL_INSUFFICIENT` (`locate_sufficient=False` + `b42_selected=[]`) and `MM_LOCAL_UNATTESTED` on MMLongBench-Doc 101 (`DeepSeek-V4.1-Flash`, `results/ablation_mm_strict_text_gate_v08.json`) raised unanswerable abstention (`75.0% → 80.6%`, `+5.6pp`) **at the cost of collapsing Chart/Figure accuracy from `45.5% → 27.3%` (`-18.2pp`) and Overall from `62.4% → 55.4%` (`-7.0pp`)**, because text-only locators cannot read pixels inside charts or images. In `v0.8.0`, these gates are strictly opt-in via `strict_abstention=True` while default mode preserves full visual recall and exposes calibrated provenance tiers (`text_verified 77.8% > vision_card_supported 60.7% > vlm_attested 41.4%`).
