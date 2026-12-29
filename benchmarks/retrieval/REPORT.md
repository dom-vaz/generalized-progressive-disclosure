# QASPER Retrieval Benchmark Report — LIVE QASPER RUN

- **Dataset:** QASPER dev v0.3 (qasper-dev-v0.3.json) (27 papers, 100 questions)
- **Decision model:** `gemini-decision-2` ($0.10 / 1M input, $0.00 output)
- **Generators:** `gemini-4-hydrogen` ($1.50 / $7.50, cached $0.075) · `gemini-4-neon` ($3.00 / $15.00, cached $0.15)
- **GPD token walls:** single = `2000` · corpus = `2800` tokens
- **Cost accounting:** Total USD includes 100% of `gemini-decision-2` routing tokens + generator input (with cached rate when cached) + output/thinking tokens. **Total billed across recorded rows:** `$49.803`.

## Single-Paper Mode

| Generator | Arm | N | Answer F1 | Ev Recall | Judge | Avg Gen In | Avg Think | Avg Dec In | Cost / 100 Qs | Avg Latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemini-4-hydrogen` | `full` | 100 | 0.446 | 1.000 | 0.679 | 5,361 | 572 | 0 | $1.263 | 2,927.7 |
| `gemini-4-hydrogen` | `chunk_k5` | 100 | 0.399 | 0.744 | 0.598 | 2,198 | 599 | 0 | $0.803 | 3,056.5 |
| `gemini-4-hydrogen` | `chunk_k10` | 100 | 0.437 | 0.927 | 0.666 | 3,937 | 628 | 0 | $1.090 | 3,112.7 |
| `gemini-4-hydrogen` | `gpd` | 100 | 0.426 | 0.899 | 0.639 | 1,104 | 571 | 19,850 | $0.818 | 4,003.5 |
| `gemini-4-neon` | `full` | 100 | 0.448 | 1.000 | 0.679 | 5,361 | 590 | 0 | $2.558 | 6,216.9 |
| `gemini-4-neon` | `chunk_k5` | 100 | 0.437 | 0.744 | 0.625 | 2,198 | 631 | 0 | $1.656 | 6,717.1 |
| `gemini-4-neon` | `chunk_k10` | 100 | 0.464 | 0.927 | 0.683 | 3,937 | 677 | 0 | $2.261 | 7,361.9 |
| `gemini-4-neon` | `gpd` | 100 | 0.442 | 0.899 | 0.667 | 1,104 | 686 | 19,850 | $1.622 | 7,937.9 |

## Multi-Paper Corpus Mode

| Generator | Arm | N | Answer F1 | Ev Recall | Judge | Avg Gen In | Avg Cached | Avg Think | Avg Dec In | Billed / 100 Qs | Uncached / 100 Qs | Avg Latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `gemini-4-hydrogen` | `full` | 100 | 0.403 | 1.000 | 0.678 | 131,720 | 101,229 | 655 | 0 | $5.857 | $20.282 | 10,790.0 |
| `gemini-4-hydrogen` | `chunk_k5` | 100 | 0.331 | 0.582 | 0.497 | 2,178 | 0 | 609 | 0 | $0.802 | $0.802 | 3,249.6 |
| `gemini-4-hydrogen` | `chunk_k10` | 100 | 0.393 | 0.922 | 0.614 | 4,265 | 0 | 690 | 0 | $1.186 | $1.186 | 3,757.5 |
| `gemini-4-hydrogen` | `gpd` | 100 | 0.422 | 0.828 | 0.644 | 1,251 | 0 | 694 | 65,644 | $1.393 | $1.393 | 5,893.2 |
| `gemini-4-neon` | `full` | 100 | 0.455 | 1.000 | 0.700 | 131,720 | 66,088 | 859 | 0 | $22.037 | $40.872 | 12,524.4 |
| `gemini-4-neon` | `chunk_k5` | 100 | 0.331 | 0.582 | 0.486 | 2,178 | 0 | 659 | 0 | $1.679 | $1.679 | 6,660.0 |
| `gemini-4-neon` | `chunk_k10` | 100 | 0.374 | 0.922 | 0.600 | 4,265 | 0 | 775 | 0 | $2.503 | $2.503 | 7,466.8 |
| `gemini-4-neon` | `gpd` | 100 | 0.412 | 0.828 | 0.631 | 1,251 | 0 | 787 | 65,644 | $2.275 | $2.275 | 9,581.1 |

## GPD Engine Diagnostics

| Mode | Generator | Avg Turns | Wall Rejections | Withdrawals | Replay Verified |
|---|---|---:|---:|---:|---|
| `single` | `gemini-4-hydrogen` | 5.23 | 72 | 35 | ✅ 100% |
| `single` | `gemini-4-neon` | 5.23 | 72 | 35 | ✅ 100% |
| `corpus` | `gemini-4-hydrogen` | 6.59 | 15 | 5 | ✅ 100% |
| `corpus` | `gemini-4-neon` | 6.59 | 15 | 5 | ✅ 100% |

## Corpus Question Decontextualization

QASPER was authored as a single-paper QA benchmark; many raw questions omit the paper's topic or system (for example, *"what dataset was used?"* or *"How well did the baseline perform?"*). In **Single-Paper Mode**, all questions remain 100% verbatim QASPER. In **Multi-Paper Corpus Mode**, paper-referential questions are decontextualized once via `gemini-4-hydrogen` (Choi et al., 2021 style—anchored by topic or system without pasting the verbatim paper title and without access to gold answers), while already self-contained questions stay verbatim unchanged. **All four corpus arms (`full`, `chunk_k5`, `chunk_k10`, `gpd`) receive the exact same corpus question string.**

- **Questions rewritten:** `90` / `100` (`10` left verbatim unchanged)

| Raw QASPER Question | Decontextualized Corpus Question |
|---|---|
| How do they measure which words are under-translated by NMT models? | How is word under-translation measured in neural machine translation models using gradient-based word importance? |
| Which model architectures do they test their word importance approach on? | Which neural machine translation model architectures are tested with the gradient-based word importance approach? |
| How do their models decide how much improtance to give to the output words? | How do neural machine translation models decide how much importance to give to output words in gradient-based word importance attribution? |

## Analysis & Key Findings

All 1,600 rows were evaluated under identical settings (`--thinking-level medium`, `--concurrency 4`, `gemini-decision-2` for routing and calibrated judging, and identical decontextualized corpus questions across all four corpus arms; raw trace saved in `results/qasper-100-final.jsonl`).

### 1. Cleaner Context Beats Bigger Chunks at Corpus Scale
In **Multi-Paper Corpus Mode** (27 papers, 131,720 tokens), GPD outperforms **both `chunk_k5` and `chunk_k10`** on **Answer F1 and Judge** across both generators — even though `chunk_k10` achieved higher raw Evidence Recall (`0.922` vs `0.828`):
- **Signal-to-noise precision:** `chunk_k10` injects `4,265` tokens of fixed 400-token sliding windows across multiple papers, introducing distracting near-miss chunks. GPD discloses **`1,251` tokens** of hierarchically targeted verbatim paragraphs (**3.4× smaller than `chunk_k10`** and **99.1% fewer generator input tokens than `full`**).
- **`gemini-4-hydrogen`:** GPD reaches **`0.422` Answer F1** — beating **`full` (`0.403`)**, `chunk_k10` (`0.393`), and `chunk_k5` (`0.331`) — and **`0.644` Judge** (vs `0.614` on `chunk_k10`), at **`$1.39` / 100 Qs** (**4.2× cheaper than cached `full`** and **14.6× cheaper than uncached `full`**).
- **`gemini-4-neon`:** GPD beats `chunk_k10` on both **Answer F1 (`0.412` vs `0.374`)** and **Judge (`0.631` vs `0.600`)** while **costing less than `chunk_k10`** (`$2.28` vs `$2.50`), **9.7× less than cached `full`** (`$22.04`), and **18.0× less than uncached `full`** (`$40.87`), reaching **90.1% of `full` Judge quality (`0.631` vs `0.700`)**.

### 2. Empirical Validation of Scale Crossover (He et al., `arXiv:2607.17598`)
Comparing Single-Paper Mode (~5,361 tokens) against Multi-Paper Corpus Mode (131,720 tokens) directly confirms the scale crossover predicted in the prior-art survey:
- **Single-Paper Mode:** When a whole paper easily fits in ~5.3k tokens, `full` is already inexpensive and strong (`0.679` Judge). GPD still reaches **98.2% of `full` Judge quality on Neon (`0.667` vs `0.679`)** as the **cheapest arm (`$1.62` vs `$2.56`)** using **79% fewer generator input tokens** (`1,104` vs `5,361`), and beats `chunk_k5` across every quality metric.
- **Multi-Paper Corpus Mode:** Once total context grows to 131.7k tokens, flat chunking loses precision while full-context dumps pay both high token bills and **implicit KV-cache variance** (even with static-first prompt layout and 4 concurrent threads, Gemini 4 implicit prefix caching averaged `77%` on Hydrogen and `50%` on Neon across backend replicas). GPD sidesteps the KV-cache locality lottery completely by keeping generator prompts near ~1.25k tokens.

### 3. Resolution-Based Scents (C2 / C3) and Token Walls as Guardrails
- **Resolution, not extent:** Every unit in the dynamic hierarchy (`corpus -> paper -> section_l1..section_l4 -> paragraph`, with zero max-depth cap) carries a dual-channel scent that coarsens *resolution* rather than truncating *extent*: (1) a strongly compressed factual summary precomputed once per paper via `gemini-4-hydrogen`, and (2) bottom-up extractive TOC, entity, and high-IDF keyword cues aggregated across all descendant paragraphs. This honors Conditions **C2 (Sufficiency)** and **C3 (Scent)** so `gemini-decision-2` can evaluate what lies beneath any branch before spending tokens on verbatim leaf paragraphs.
- **Token walls & withdrawals:** Although the aggregate table reports 72 single-paper and 15 corpus wall rejections, episode-level inspection shows these were concentrated in just **9 / 100 single-paper episodes** and **4 / 100 corpus episodes** (`91%` and `96%` of episodes never touched the wall; median spend was `849` / `2,000` tokens in single-paper and `914` / `2,800` in corpus). Only **1** missed-recall question in each mode hit the wall — confirming the walls acted as clean guardrails against runaway exploration on unanswerable or broad questions rather than truncating answerable queries.

### 4. Protocol Verification
Every single GPD episode (**400 / 400** across both modes and both generators) passed deterministic `Episode.replay` verification (`M5.3`) on the unchanged, zero-dependency `progressive-disclosure` core, exercising lazy extension, unbounded `Search`, hard token walls, and explicit `Withdraw` eviction under real LLM decisions.

### 5. Honest Limitations & Cost Notes
- **One-time precomputation cost:** Precomputing compressed Hydrogen scents across all 27 papers (1,500+ structural nodes) cost **~$0.75 one-time** (cached by SHA-256 content hash in `.cache/gpd-scents-hydrogen.json`) plus **~$0.02** for topic-level corpus question decontextualization. This ingest cost amortizes across all subsequent queries and generator models, but represents real upfront indexing work compared to zero-ingest full-context dumps.
- **Latency trade-off:** Sequential multi-turn navigation (`5.2`–`6.6` `gemini-decision-2` turns/episode) adds **~1–2 seconds** over single-shot BM25 `chunk_k10` (`5.9s` vs `3.8s` Hydrogen; `9.6s` vs `7.5s` Neon), while still running **1.3×–1.8× faster than `full`** in corpus mode.
- **Sample size & evaluation:** Results cover 100 stratified questions across 27 QASPER dev papers. Alongside exact lexical metrics (`Answer F1`, `Evidence Recall`), calibrated correctness (`Judge`) used `gemini-decision-2` across all four arms identically.
- **Dataset attribution:** Benchmark traces under `results/` include question and paper excerpts from the QASPER dataset (*Dasigi et al., NAACL 2021, Allen Institute for AI*), used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
