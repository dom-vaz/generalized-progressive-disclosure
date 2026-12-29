# Design Rationale, Key Decisions & Open Questions

[`spec/manifest.md`](../spec/manifest.md) intentionally states **what** a conformant Generalized Progressive Disclosure engine must do, without arguing **why**. This document records the engineering rationale behind the load-bearing rules of v1.0 (referenced by manifest Annex A.3 and `[M10.3]`), followed by the known trade-offs and open questions where community feedback is actively invited for v2.

---

## 1. Ten Core Architectural Decisions

### 1.1 The Manifest Is the Product — Minimal Constitutive Core (`[M1.1]–[M1.3]`, `[M3.4]`)
- **Decision:** Commit the core engine *only* to properties without which a system is not progressive disclosure (addressable units, partially ordered strata, demand-driven transitions, additive non-negative budgets, guaranteed stop rules, and non-silent withdrawal). Leave domain mechanics — what a unit holds, how text is summarized, how tokens are counted, and how search hits are ranked — strictly to plugins.
- **Why:** If the core contained a default text summarizer or tokenizer, every abstraction would quietly bend toward LLM prompts and exclude non-text domains (like numeric time-series or UI trees). Enforcing **payload and scent opacity (`[M3.4]`)** makes domain independence structural rather than aspirational.

### 1.2 Pure Sans-I/O State Machine & Host-Called Payload Source (`[M4.1]`, `[M6.2]`, `[M6.13]`)
- **Decision:** The core performs zero I/O (`[M6.2]`), exposes no wire format, mandates no sync vs. async calling convention (`[M1.3]`), and **never proxies payload fetches** — the host calls `Payload Source.payload(id)` directly (`[M6.13]`).
- **Why not proxy `payload(id)` through the core to enforce an access gate?** We evaluated and rejected proxying payloads through the core for four reasons:
  1. It blocks hosts from prefetching/warming promising `Frontier` payloads in parallel before issuing a `Disclose` demand.
  2. Fetching raw bytes changes no disclosure `State` and requires no Event Log entry, so putting it in the state machine adds hot-path overhead for zero state value.
  3. Access control belongs to the host/provider before units enter `Material`.
  4. Keeping the core pure lets a single Sans-I/O generator drive both synchronous (`Episode`) and asynchronous (`AsyncEpisode`) APIs with zero code duplication or behavioral drift.

### 1.3 Why Condition C4 Excludes Clock-Driven Progressive Query Processing
- **Context:** Progressive database/analytics engines refine approximate answers on a timer until a deadline. They satisfy Strata (**C1**), Sufficiency (**C2**), and Scarcity (**C5**), yet GPD excludes them under **C4 (Demand)**.
- **Why keep C4 strict?** Three reasons — the third comes from the math of the model itself:
  1. Without consumer control over advance, **Scent (C3)** becomes decorative because the consumer cannot act on what it sees.
  2. A clock hands budget allocation to the engine rather than the consumer.
  3. Strata form a **partial order with independent branches (`[M3.1]`)**. A clock must either refine every branch uniformly or guess which branch matters; only an explicit `Demand` tells the engine *where* to drill deep while leaving sibling branches coarse.

### 1.4 Two Forms of Scarcity: Hard `wall` vs. Soft `gradient` (`[M3.17]`, `[M3.18]`)
- **Decision:** Every budget declares `form: "wall"` (exceeding `limit` rejects the demand atomically, `[M4.13]`) or `form: "gradient"` (exceeding `limit` succeeds and emits `limit_crossed`, `[M4.15]`).
- **Why:** Defining scarcity solely as *"the material does not fit"* fails on modern 128k–1M-token LLMs where an entire document or small corpus *fits*, yet every unneeded paragraph costs money, adds latency, misses KV caches, and dilutes model attention. Modeling `gradient` scarcity covers cost/quality pressure while keeping Condition C5 falsifiable via a sharp test: *if unneeded material is completely harmless, skip GPD and show everything.*

### 1.5 Monotonic Lazy Material Growth & Buffered Atomic Extensions (`[M3.12]–[M3.16]`, `[M4.10]`, `[M4.14]`)
- **Decision:** `Material` is passed to `open` as an immutable value (`[M3.16]`), and each `Episode` may grow its own `Material` monotonically via `extend(u)` on `covers = "pending"` units (`[M4.5]`, `[M4.14]`). Extensions are validated in a scratch buffer and committed *only* if every check in the batch passes (`[M4.10]`).
- **Why:** Real corpora, codebases, and dynamically summarized documents cannot materialize millions of unit skeletons and scents upfront before the first demand. Requiring **Frontier completeness (`[M3.11]`, `O-4`)** — only one step ahead of `disclosed` — makes `open` cheap while recording `material_extended` events preserves 100% deterministic replay (`[M5.3]`).

### 1.6 First-Class `Search` Demand: Two Bounds, Never Mixed (`[M3.10]`, `[M4.19]–[M4.23]`)
- **Decision:** When a stratum has too many children to list (e.g., 10,000 documents), its parent declares `covers = "unbounded"` (a **search target**, typically a zero-cost root). `Search(target, query, count)` asks a `Selector` plugin for up to `count` hits and places them onto the `Frontier` at **zero budget cost** (`disclose = false`), or atomically wall-checks, extends, and discloses them (`disclose = true`).
- **Why:** Doing retrieval invisibly *before* `open` hides what was filtered out, prevents mid-episode follow-up searches, and makes top-level hits non-withdrawable roots. Making `Search` a protocol demand keeps two distinct bounds clean: **`count` bounds the zero-cost offer; `wall` bounds the paid disclosure.** Because `Frontier` is an unordered set (`[M3.30]`), `Selector` plugins embed rank/score cues into each hit's `scent`.

### 1.7 Connected `disclosed` (Not a Strict Down-Set) & Cascading `Withdraw` (`[M3.21]–[M3.23]`, `[M4.17]`, `[M4.18]`)
- **Decision:** In a DAG where a unit has multiple parents (`[M3.8]`), the unit becomes `available` as soon as **at least one** parent is disclosed (`[M3.28]`), and `disclosed` must remain **connected to roots** (`[M3.23]`) rather than a full order-theoretic down-set (`[M3.22]`, withdrawn during conformance testing). Withdrawing a unit cascades to any disclosed descendant that **loses its last disclosed chain to a root**, emitted *most recently disclosed first* (`[M4.17]`).
- **Why:** Requiring *every* parent in a DAG to be disclosed before a shared child appears in the Frontier causes **burial**: a consumer five levels deep in Branch A could never discover a relevant child that also refines an unopened node in Branch B. Conversely, allowing `Withdraw` without cascade leaves disconnected "holes" (a fine child floating beneath a withdrawn parent), breaking top-down coherence (`O-1`). Ordering cascades *most recently disclosed first* guarantees identical Event Logs across every language implementation without requiring comparable unit IDs.

### 1.8 Three-Condition `exhausted` Rule (`[M4.27]`)
- **Decision:** An episode stops automatically as `exhausted` only when **all three** hold: (1) no available unit fits under every `wall`, (2) no non-root unit is in `disclosed`, and (3) no search target is in `disclosed`.
- **Why:** If a non-root unit is disclosed, the host can `Withdraw` it to free headroom and keep going. If a search target is disclosed, the host can `Search` for smaller candidates (and without condition 3, every corpus episode opening on a single zero-cost search target with an empty initial Frontier would die as `exhausted` at `open`!).

### 1.9 Testable Plugin Obligations & Domain Oracles (`[M7.1]`, `[M7.2]`)
- **Decision:** Content invariants that an opaque core cannot verify — **Coherence (`O-1`)**, **True Coarsening (`O-2`)**, **Cost Honesty (`O-3`)**, and **Frontier Completeness (`O-4`)** — are normative `MUST`s on plugins, declared in the conformance declaration (`[M8.3]`), and paired with black-box test templates in `runner.py obligations` completed by domain-specific **oracles**.
- **Why:** "Conformant" becomes vacuous if a plugin can advertise a 10-token scent for a 5,000-token payload or serve contradictory summaries. Oracles let domains verify what is mechanically checkable (for example, [`progressive-disclosure-timeseries`](../impl/python/packages/progressive-disclosure-timeseries/) verifies `O-2` True Coarsening mathematically via interval/min/max containment) and declare `"not-tested"` honestly where human/LLM judgment is required.

### 1.10 ASD-STE100 Scoped Strictly to `spec/` + Shared Major Versioning (`[M8.5]`, `[M10.1]`)
- **Decision:** Normative files in [`spec/`](../spec/) use **ASD-STE100 Simplified Technical English (Issue 8)** with US English spelling, while [`README.md`](../README.md) and [`docs/`](./) use natural US technical prose. Implementations share their **major** version (`1.x.y` ↔ manifest `1.*`) while minor/patch versions move independently (`[M8.5]`).
- **Why:** Controlled technical English eliminates syntactic ambiguity in `spec/manifest.md` for both international engineers and coding agents, while natural prose in `docs/` lets tutorials, trade-offs, and motivation read like human writing rather than an aircraft maintenance manual.

---

## 2. Known v1 Limits & Open Questions for v2 (Feedback Welcome!)

Version `1.0.0` deliberately kept the core small. Below are the sharpest open design questions we encountered during validation and benchmarking — **if you have experience or strong opinions on any of these, please share them in GitHub Issues or Discussions**:

1. **Modeling Frontier Scent Cost (`[M3.30]` Annex A.2):**  
   In v1, inspecting `frontier()` spends `0` of the Episode's disclosed budget. In human UIs and viewport charts that is exact, but in LLM agent loops a decision/routing model still spends prompt tokens reading the Frontier's scents (bounded today by `Search.count` and host-side Frontier caps, and accounted explicitly in our [QASPER benchmark](../benchmarks/retrieval/REPORT.md)). *Should a future optional conformance level model a dual "routing/Frontier budget" alongside the disclosed context budget, or keep routing cost strictly in the host?*
2. **Strata That Replace Coarser Strata on Screen (Non-Additive Display Budgets):**  
   In [`progressive-disclosure-timeseries`](../impl/python/packages/progressive-disclosure-timeseries/), zooming into 1-minute buckets replaces the 1-hour parent bucket visually on screen, while the core's additive `rows` budget still counts the parent (`rows fetched/held`, which *is* additive, vs. `rows drawn`, which is non-additive). *Is there a clean way to express replacement/discount strata in v2 without breaking additive budget termination proofs?*
3. **Post-Fetch Actual-Cost Reconciliation:**  
   In v1, `spent` sums declared `cost.estimate` values over `disclosed` (`[M3.25]`), and accuracy is governed by `O-3` (`estimate ± tolerance`). *Do real-world streaming or external-API plugins need an optional `Reconcile` demand when true post-fetch token counts diverge from pre-fetch estimates?*
4. **Concurrent Demand Conformance Level:**  
   v1 processes demands sequentially per Episode (`[M4.2]`) so Event Logs are totally ordered and deterministic (`[M9.1]`), relying on batch demands (`Disclose([u1, u2, ...])`) for parallel I/O outside the core. *Which multi-agent workloads genuinely require concurrent overlapping mutations on a single Episode?*
5. **Property-Based Conformance Fuzzing & Multi-Language Matrix:**  
   Expanding the 42 hand-crafted JSON cases with a language-neutral seed-deterministic DAG generator and tracking community ports (Rust, TypeScript, Go, Java, C#) in a Bowtie-style conformance matrix.
