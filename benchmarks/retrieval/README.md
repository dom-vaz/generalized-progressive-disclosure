# QASPER Retrieval Benchmark (Quality & Cost)

This isolated benchmark compares **Generalized Progressive Disclosure (GPD)** against standard retrieval baselines on the **QASPER** scientific-paper QA dataset (`qasper-dev-v0.3.json`), measuring both **answer quality** and **total dollar/token cost**.

It lives completely outside `spec/` and `impl/python/packages/progressive-disclosure/` so the core engine stays zero-dependency.

## Experimental Design

### Modes (testing He et al., `arXiv:2607.17598`)
1. **Single-Paper Mode (`single`):** Each episode opens one paper across **all available structural levels with no max depth limit** (`paper` → `section_l1` → … → `section_lD` → `paragraph`) under a hard token `wall` and unlimited navigation turns (`--max-turns None`).
2. **Multi-Paper Corpus Mode (`corpus`):** All sampled papers sit behind a single zero-cost `unbounded` corpus search target (section-max + scent-enriched BM25 Selector → candidate papers → full dynamic section/subsection tree → individual paragraphs), exercising `Search`, `Disclose`, and explicit `Withdraw` eviction across the entire corpus. Because QASPER was authored as a single-paper dataset (many raw questions omit the paper's topic, e.g. *"what dataset was used?"*), paper-referential corpus questions are decontextualized once via `gemini-4-hydrogen` (Choi et al., 2021 style—anchored by topic/system without pasting the verbatim paper title and without access to gold answers) and passed **identically to all four arms** (`--decontextualize-corpus`, enabled by default; Single-Paper mode stays 100% verbatim QASPER).

### Arms (same shared generator model across every arm)
1. **Full-Context Dump (`full`):** Entire paper (`single`) or entire corpus (`corpus`). Prompts place the shared context **before** the question and group `full` calls back-to-back so **Gemini 4 implicit prefix caching** hits automatically (95% input discount on repeated prefixes >=4,096 tokens, reporting both billed cached cost and uncached equivalent list price).
2. **Top-*k* Chunk RAG (`chunk_k5`, `chunk_k10`):** Fixed 400-token sliding chunks (50-token overlap) retrieved with Okapi BM25.
3. **GPD + `gemini-decision-2` (`gpd`):** Every unit carries a dual-channel scent combining (a) a strongly compressed factual summary precomputed once per paper via `gemini-4-hydrogen` (cached in `.cache/gpd-scents-hydrogen.json`) and (b) extractive TOC / child headings + salient entities, acronyms, and high-IDF terms bubbled up from all descendant paragraphs. `gemini-decision-2` (`/v1beta/decisions`, **$0.10 / 1M input, $0.00 output**) evaluates every Frontier unit's scent and an answer-sufficiency check in a single parallel pass, driving `Disclose` / `Search` / `Withdraw` / `Close` on the unchanged `progressive-disclosure` core with no artificial depth/turn limit. Episodes are verified via `Episode.replay` and cached in a sidecar file (`*.gpd-episodes.jsonl`) so both generators share identical disclosed contexts without duplicate decision calls.

### Models (December 2026 Gemini API Pricing)
- **Decision model (default):** `gemini-decision-2` ($0.10 / 1M input, $0.00 output)
- **Scent precomputation (one-time per corpus):** `gemini-4-hydrogen` (cached on disk by content hash)
- **Shared generators:**
  - `gemini-4-hydrogen` ($1.50 / 1M input, $0.075 cached, $7.50 / 1M output)
  - `gemini-4-neon` ($3.00 / 1M input, $0.15 cached, $15.00 / 1M output)

Total cost for GPD includes **100% of `gemini-decision-2` input tokens** plus generator input, output, and thinking tokens.

## Safety & Transparency Features

- **Resumable JSONL persistence:** Every completed call flushes immediately; restarting skips completed `(mode, model, arm, question_id)` entries.
- **Pre-run cost preflight:** Prints exact pending calls and estimated USD before the first API call (and prompts for confirmation in interactive terminals unless `--yes` is passed).
- **Live per-call progress:** Streams `[done/total %]`, token counts (`in`, `cached`, `out`, `thk`), per-call cost, session spend, cumulative spend, and ETA.
- **Hard budget guard (`--max-cost-usd`):** Stops cleanly before exceeding a session USD cap and writes a partial report.
- **Zero-cost report rendering (`--report-only`):** Rebuilds `REPORT.md` from any saved JSONL file with zero API calls.
- **Thinking controls (`--thinking-level`, `--thinking-budget`):** Defaults to `--thinking-level medium` to avoid runaway multi-thousand-token reasoning loops while preserving quality (pass `--thinking-level none` to use the provider default).
- **Concurrent execution (`--concurrency`):** Defaults to `4` worker threads per arm (pass `--concurrency 1` for sequential execution). In `corpus / full`, the runner primes the first pending call before fanning out across workers so Gemini 4 implicit prefix caching warms cleanly instead of triggering simultaneous cold misses. All JSONL writes, sidecar cache updates, and budget checks are lock-protected.

## Commands

### 1. Offline Dry-Run (zero API calls)

```bash
cd benchmarks/retrieval
uv run gpd-bench --dry-run --mode both --models hydrogen,neon --output /tmp/dry.jsonl --report /tmp/DRY_REPORT.md
```

### 2. Render Report Tables from Saved Results ($0 cost, 100% offline)

```bash
cd benchmarks/retrieval
uv run gpd-bench --output results/qasper-100-final.jsonl \
  --report /tmp/REPRODUCED_REPORT.md --report-only
```

### 3. Precompute Scents & Decontextualized Corpus Questions with Hydrogen and Inspect Examples

```bash
export GEMINI_API_KEY="your-key-here"
cd benchmarks/retrieval
uv run gpd-bench --download-qasper --limit 100 \
  --precompute-only --show-scent-examples 2 --show-corpus-questions 10
```

### 4. Pilot on 10 Example Questions (`gpd` arm only, ~$0.30)

```bash
uv run gpd-bench --download-qasper --limit 10 \
  --mode both --models hydrogen,neon --arms gpd \
  --max-cost-usd 2.0 --output results/qasper-pilot-10.jsonl --report results/PILOT_10.md
```

### 5. Run Full Live QASPER Benchmark (Defaults: `gemini-decision-2`, `--thinking-level medium`, `--concurrency 4`, unlimited depth)

```bash
export GEMINI_API_KEY="your-key-here"
cd benchmarks/retrieval
uv run gpd-bench --download-qasper --limit 100 \
  --mode both --models hydrogen,neon --cache-corpus-full \
  --max-cost-usd 20.0 --output results/qasper-100-v2.jsonl --report REPORT_V2.md
```

*(Pass `--thinking-level none` if resuming an older run recorded with provider-default thinking, or `--concurrency 1` for single-threaded execution.)*

## License & Dataset Attribution

The benchmark harness code is licensed under Apache-2.0 (see root [`LICENSE`](../../LICENSE) and [`NOTICE`](../../NOTICE)). The saved evaluation traces under [`results/`](results/) contain paper and question excerpts derived from the **QASPER** dataset (*Dasigi et al., NAACL 2021, Allen Institute for AI*), which is licensed under [**CC BY 4.0**](https://creativecommons.org/licenses/by/4.0/).
