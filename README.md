# Generalized Progressive Disclosure

**A language-independent specification, conformance suite, and reference engine for delivering information in layers — coarsest useful view first, finer detail only on demand, always inside a measurable budget.**

> **Explainer Video (9 min):** [Watch *Generalized Progressive Disclosure: Beyond Chunk RAG & Ad-Hoc Agent Context* on YouTube](https://youtu.be/EqqB5uEjHdg)

---

## Why this exists

Across the industry, teams keep building systems that do some form of progressive disclosure — often intuitively, from scratch, and without a shared definition:

- **AI and RAG teams** slice documents into fixed chunks, inject an arbitrary top-*k* into an LLM context, and silently drop history when the window fills up.
- **Agent frameworks** invent bespoke two-step tool discovery or three-tier skill loaders with ad-hoc token accounting.
- **UI, docs, and observability teams** build custom expand/collapse trees, trace viewers, and zoomable charts that each reinvent state tracking and eviction.

Without a clear model underneath, these ad-hoc systems hit the exact same failure modes: **fragmentation** (handing over a cut slice instead of a low-resolution whole), **no scent** (hiding what else exists and what it costs), **cost cliffs** (blowing a budget mid-request), and **silent eviction** (dropping context without telling the consumer).

**Generalized Progressive Disclosure (GPD)** exists for two goals:

1. **Give engineers a rigorous, domain-agnostic definition** of what progressive disclosure actually is — and how to build an engine for it cleanly, without hardcoding documents, tokens, or UI assumptions into the core.
2. **Give coding agents a blueprint they can execute and verify.** The normative specification ([`spec/manifest.md`](spec/manifest.md)) is written in unambiguous ASD-STE100 Simplified Technical English with 95 numbered rules, paired with a language-agnostic 42-case conformance suite and automated black-box runner. Point any coding agent at `spec/`, ask it to implement the engine in Rust, Go, TypeScript, Java, or C#, and let it verify itself against all 42 cases automatically.

### Standing on existing research — one unified take (feedback welcome)

GPD does not claim to invent progressive disclosure from thin air. It aggregates and formalizes proven ideas developed across **human-computer interaction** (Carroll & Carrithers; NN/g), **multiresolution computer graphics** (Clark's Level-of-Detail; Williams' mipmaps → *resolution vs. extent*), **Information Foraging Theory** (Pirolli & Card → *information scent*), **pedagogy** (Bruner → *true coarsening*), **budgeted optimization over partial orders** (anytime algorithms; precedence-constrained knapsack), and **modern AI context engineering** (MCP's `progressive-disclosure-wg`, `agentskills.io`, hierarchical/tree RAG such as `RAPTOR` and `PageIndex`, foraging agents like `InForage`, and scaling studies like He et al., `arXiv:2607.17598`), verified using a CommonMark / JSON Schema *Bowtie*-style harness.

Version `1.0` is published as an open synthesis and a starting point — critical feedback, edge cases, and community ports are warmly invited. See [`docs/prior-art.md`](docs/prior-art.md), [`docs/design-rationale.md`](docs/design-rationale.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## How it works

The engine is a pure, deterministic state machine. It never reads your content, performs no I/O, and chooses nothing on its own.

```mermaid
flowchart LR
    Host["Host / Consumer<br/>(Human, UI, or LLM Agent)"]
    Core["GPD Core<br/>(Pure State Machine)"]
    Plugins["Domain Plugins<br/>(Material Provider · Selector)"]
    Payload["Payload Source<br/>(Called by Host)"]

    Core -- "Frontier (available units, scents, costs, headroom)" --> Host
    Host -- "Demand (Disclose · Withdraw · Search · Close)" --> Core
    Core -- "extend() / search() when needed" --> Plugins
    Plugins -- "New units & edges (recorded as events)" --> Core
    Host -. "Fetch payloads of disclosed units" .-> Payload
```

1. **Coarse roots open first.** An `Episode` starts with the coarsest layer disclosed and computes the `Frontier` — every next unit the consumer can request, its `scent` (short description), and its `cost`.
2. **The consumer decides; the engine enforces the rules.** The host sends atomic `Demand`s (`Disclose`, `Withdraw`, `Search`, or `Close`). The core checks graph validity, enforces hard budget **walls**, flags soft budget **gradients**, and records every transition in an exact, replayable **Event Log**.
3. **Domains live in plugins.** Parsers, tokenizers, rankers, and summarizers never enter the core.

---

## The paradigm in five conditions

A system performs progressive disclosure when all five conditions hold (see [`docs/concepts.md`](docs/concepts.md)):

| # | Condition | Meaning |
|---|---|---|
| **C1** | **Strata** | Material is organized into ordered levels of detail, from coarse to fine (a partial order, not just a line). |
| **C2** | **Sufficiency** | Each level is a complete view at lower resolution — a blurry photo of the whole dog, never a cut fragment. |
| **C3** | **Scent** | Each level reveals what lies beyond it and roughly what it costs before the consumer spends anything. |
| **C4** | **Demand** | Finer detail arrives only when asked for — never silently, automatically, or on a timer. |
| **C5** | **Scarcity** | Extra detail costs a measurable resource (a hard **wall** or a soft **gradient**). If unneeded detail is harmless, show everything. |

Traditional chunk-based RAG fails **C2** (a chunk is a fragment of *extent*, not a level of *resolution*). Lazy loading fails **C3** and **C4** (it hides itself). Progressive query processing fails **C4** (a clock drives refinement instead of a demand).

### Chunk RAG vs. Generalized Progressive Disclosure in 30 seconds

Suppose a user asks *"What is our refund policy for digital goods?"* across **412 policy documents** under a strict **400-token context budget** (full trace in [`docs/retrieval-walkthrough.md`](docs/retrieval-walkthrough.md)):

| Step | Traditional Top-*k* Chunk RAG (Extent) | GPD Retrieval Episode (Resolution) |
|---|---|---|
| **1. Discovery** | Slices all 412 docs into fixed 400-token chunks; retrieves top-5 blindly (**~2,000 tokens** — 5× over a 400-token budget, or truncated to 1 orphan chunk). | Opens 1 zero-cost corpus root. `Search(count=4)` puts 4 candidate document **titles + token costs** onto the **Frontier** (**0 context tokens spent**). |
| **2. Coherence (C2)** | Chunk #7 starts mid-sentence (`"...within 14 days unless..."`) without its parent heading — physical goods, digital goods, or subscriptions? Unknown. | Discloses 2 promising titles (`20 tok`), reads section scents, and drills into *Refund Policy → Digital Goods* and *Digital Goods Terms → Refunds* summaries (`80 tok`) and full texts (`350 / 400 tok`). Every layer is a coherent whole. |
| **3. Guardrails & eviction (C5)** | None. Duplicate or dead-end chunks stay in the prompt; overflow silently drops history. | Asking for 2 more sections (`+60 tok = 410 > 400`) is **rejected atomically** (`wall`). Spotting duplicate text, the host explicitly **`Withdraw`s** *Digital Goods Terms* (`-120 tok` → `230 / 400`), loads *Exceptions* (`+30`), checks *Subscriptions* (`+10`), and **`Close`s** at **270 / 400 tokens** across 29 replayable events — leaving 405 docs untouched. |

---

## A first look (Python reference implementation)

The Python reference package (`progressive-disclosure`) has zero runtime dependencies and runs the exact same core across synchronous (`Episode`) and asynchronous (`AsyncEpisode`) APIs:

```python
from progressive_disclosure import (
    BudgetDeclaration,
    Close,
    Cost,
    DemandRejected,
    Disclose,
    Episode,
    Material,
    Strata,
    Unit,
    Withdraw,
)

# Define strata (coarse -> fine) and a hard token wall
material = Material(
    strata=Strata.chain("index", "summary", "body"),
    budgets=(BudgetDeclaration("tokens", "tokens", "wall"),),
    units=(
        Unit("triage", "index", "Incident triage skill", {"tokens": Cost(10)}),
        Unit("triage/summary", "summary", "5-step triage overview", {"tokens": Cost(25)}),
        Unit("triage/body", "body", "Full runbook & rollback commands", {"tokens": Cost(80)}),
        Unit("sql", "index", "Read-only warehouse SQL skill", {"tokens": Cost(10)}),
        Unit("sql/summary", "summary", "Safe query rules & limits", {"tokens": Cost(30)}),
    ),
    edges=(
        ("triage/summary", "triage"),
        ("triage/body", "triage/summary"),
        ("sql/summary", "sql"),
    ),
)

episode = Episode.open(material, {"tokens": 140})

# Inspect the Frontier before spending anything
print([(u.id, u.cost["tokens"].estimate) for u in episode.frontier().available])

# Drill deep into one branch
episode.apply(Disclose(("triage/summary",)))
episode.apply(Disclose(("triage/body",)))  # spent: 125 / 140

# Ask for sql/summary (cost 30) -> exceeds the 140-token wall atomically
rejected = episode.apply(Disclose(("sql/summary",)))
assert isinstance(rejected[0], DemandRejected) and rejected[0].reason == "wall"

# Evict the heavy body explicitly (never silent), then retry
episode.apply(Withdraw(("triage/body",)))  # spent: 45 / 140
episode.apply(Disclose(("sql/summary",)))  # spent: 75 / 140
episode.apply(Close())

# Every episode is deterministically replayable from its Event Log
rebuilt = Episode.replay(material, {"tokens": 140}, episode.events)
assert rebuilt.state == episode.state
```

Run the full agent skill-loader walkthrough (including lazy extension) from the repo root:

```bash
uv run --project impl/python impl/python/examples/agent_skills_demo.py
```

---

## Proven across four domains on an unchanged core

The core never reads payloads and never changes per domain. This repository ships four working examples proving it:

| Domain | Where | Shape | Payload | Budget |
|---|---|---|---|---|
| **Document navigation** | [`progressive-disclosure-markdown`](impl/python/packages/progressive-disclosure-markdown/) | Pull | Markdown text | `words` (gradient) |
| **Progressive disclosure retrieval** | [`progressive-disclosure-retrieval`](impl/python/packages/progressive-disclosure-retrieval/) | Pull + BM25 `Search` | Document corpus | `words` (wall) |
| **Time-series level of detail** | [`progressive-disclosure-timeseries`](impl/python/packages/progressive-disclosure-timeseries/) | **Push** (`ZoomHost`) | **Numeric aggregates** | `rows` (wall) |
| **Agent skill & tool loading** | [`examples/agent_skills_demo.py`](impl/python/examples/agent_skills_demo.py) | Pull + eviction | Skill instructions | `tokens` (wall) |

---

## Empirical retrieval benchmark (QASPER)

To test GPD under real LLM workloads — without adding a single dependency or line of code to the core — we built an isolated benchmark harness ([`benchmarks/retrieval/`](benchmarks/retrieval/)) comparing **Full-Context Dump (`full`)**, **Top-*k* BM25 Chunk RAG (`chunk_k5`, `chunk_k10`)**, and **GPD + `gemini-decision-2` (`gpd`)** on 100 QASPER scientific-paper QA questions (27 papers, 131,720 corpus tokens) across both `gemini-4-hydrogen` and `gemini-4-neon`.

**Multi-Paper Corpus Mode (27 papers · 131,720 tokens · `medium` thinking · topic-decontextualized corpus queries):**

| Generator | Arm | Answer F1 | Ev Recall | Judge | Avg Gen In | Billed / 100 Qs | Uncached / 100 Qs |
|---|---|---:|---:|---:|---:|---:|---:|
| `gemini-4-hydrogen` | `full` | 0.403 | 1.000 | 0.678 | 131,720 | $5.86 *(77% cached)* | $20.28 |
| `gemini-4-hydrogen` | `chunk_k10` | 0.393 | 0.922 | 0.614 | 4,265 | $1.19 | $1.19 |
| **`gemini-4-hydrogen`** | **`gpd`** | **0.422** | **0.828** | **0.644** | **1,251** | **$1.39** | **$1.39** |
| `gemini-4-neon` | `full` | 0.455 | 1.000 | 0.700 | 131,720 | $22.04 *(50% cached)* | $40.87 |
| `gemini-4-neon` | `chunk_k10` | 0.374 | 0.922 | 0.600 | 4,265 | $2.50 | $2.50 |
| **`gemini-4-neon`** | **`gpd`** | **0.412** | **0.828** | **0.631** | **1,251** | **$2.28** | **$2.28** |

- **Cleaner context beats bigger chunks:** On both models, GPD beats both `chunk_k5` and `chunk_k10` on Answer F1 and calibrated Judge score while sending **3.4× fewer generator tokens than `chunk_k10`** and **99.1% fewer than `full`** (`1,251` vs `131,720`). On Hydrogen, GPD (`0.422` F1) beats even `full` (`0.403`).
- **4×–18× lower cost than full-context dumps:** On Neon, GPD costs less than `chunk_k10` (`$2.28` vs `$2.50`), **9.7× less than cached `full`** (`$22.04`), and **18.0× less than uncached `full`** (`$40.87`), with 100% of `gemini-decision-2` routing tokens included in the total.
- **100% deterministic replay:** All **400 / 400** live GPD episodes passed `Episode.replay` verification (`M5.3`) on the unchanged core, exercising arbitrary-depth lazy extension, unbounded `Search`, hard token walls, and explicit `Withdraw` eviction.

See [`benchmarks/retrieval/REPORT.md`](benchmarks/retrieval/REPORT.md) for the complete single-paper + corpus tables, resolution-based scent design, one-time precomputation costs, and honest limitations.

---

## When to use this — and when not to

**Use Generalized Progressive Disclosure when:**
- Your material is larger than the consumer's budget — or extra material degrades quality (LLM context, human attention, terminal rows, pixels).
- You need auditable, deterministic, replayable disclosure state with explicit eviction and budget enforcement.
- You want multiple languages or coding agents to build compatible engines against a single conformance suite.

**Do NOT use it when:**
- Everything comfortably fits and unneeded detail is harmless (show it all — condition C5 fails).
- Your data is atomic and cannot be meaningfully coarsened, such as a phone number or password (condition C1 fails).
- A single-shot, low-latency top-*k* lookup over a small store is already good enough — progressive disclosure trades extra round-trips and upfront coarsening for precision and budget control.

---

## Repository map

| Path | What it is |
|---|---|
| [`spec/manifest.md`](spec/manifest.md) | **The normative specification** (v1.0.0): 95 numbered rules in ASD-STE100 Simplified Technical English, completely language-independent. |
| [`spec/conformance/`](spec/conformance/) | 42 data-only JSON conformance cases, schemas, coverage map, and black-box adapter protocol. |
| [`tools/conformance-runner/`](tools/conformance-runner/) | Shared runner (`self-check`, `coverage`, `run`, `obligations`) for testing any language implementation. |
| [`impl/python/`](impl/python/) | Zero-dependency Python 3.12+ reference implementation, three domain plugin packages, and the agent skill demo. |
| [`benchmarks/retrieval/`](benchmarks/retrieval/) | Isolated QASPER retrieval benchmark harness (`gemini-decision-2` + `gemini-4-hydrogen`/`neon`) and [`REPORT.md`](benchmarks/retrieval/REPORT.md). |
| [`docs/`](docs/) | Guides for understanding the paradigm, using Python, writing plugins, and implementing the spec (by hand or with a coding agent). |

---

## Where to go next

- **Watch the 9-minute visual walkthrough:** [YouTube Explainer Video](https://youtu.be/EqqB5uEjHdg)
- **Understand the paradigm & 5-question litmus test:** [`docs/concepts.md`](docs/concepts.md)
- **Follow a step-by-step 412-document retrieval walkthrough:** [`docs/retrieval-walkthrough.md`](docs/retrieval-walkthrough.md)
- **Explore the research & ecosystem work GPD builds upon:** [`docs/prior-art.md`](docs/prior-art.md)
- **Read the v1 design rationale & open questions for v2:** [`docs/design-rationale.md`](docs/design-rationale.md)
- **Get started in Python:** [`docs/quickstart.md`](docs/quickstart.md)
- **Connect your own domain or data store:** [`docs/plugin-authors.md`](docs/plugin-authors.md)
- **Implement the manifest in another language (or unleash a coding agent on `spec/`):** [`docs/implementers.md`](docs/implementers.md)
- **Read the exact normative rules:** [`spec/manifest.md`](spec/manifest.md)
- **Share feedback, challenge the model, or contribute a language port:** [`CONTRIBUTING.md`](CONTRIBUTING.md)

## License

Apache-2.0 across the specification, conformance suite, and reference implementation. See [`LICENSE`](LICENSE).
