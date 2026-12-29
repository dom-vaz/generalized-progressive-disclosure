# Concepts: The Paradigm Behind Generalized Progressive Disclosure

"Progressive disclosure" is used everywhere — from UX guidelines to MCP tool discovery to AI agent skill files. Yet most implementations share only the label, not a rigorous definition.

This guide explains the exact conceptual model behind **Generalized Progressive Disclosure (GPD)**: the five necessary conditions, the failure modes they prevent, and why the distinction between *resolution* and *extent* matters so much for modern retrieval and agent systems.

---

## The five conditions

A system performs progressive disclosure if and only if **all five** conditions hold:

### C1 — Strata (Ordered levels of detail)
Material must have more than one level of detail, ordered from coarse to fine:
- **Example:** World map → country map → city map → street map.
- **Ordered levels, not flat parts:** Three photos of a dog — head, tail, and feet — are three *parts* at the same fidelity, with no coarse-to-fine order. Strata require levels of resolution.
- **Counterexample (atomic data):** A phone number or password. "Starts with 5" is not a useful coarser phone number — atomic data cannot be progressively disclosed.
- **Partial order, not just a line:** Two branches can go to different depths independently. A reader can drill into Chapter 4's full text while leaving Chapter 2 at its title.

### C2 — Sufficiency (Resolution, not extent)
This is the most important condition. Each level must be a **complete view at lower fidelity**, never a cut slice of a finer level.

| Axis | What you get at each step | Analogy |
|---|---|---|
| **Resolution** (GPD) | The whole thing, less sharp | A blurry photo of the whole dog; a 3-sentence movie synopsis ("A boy finds a dragon egg and hides it from his parents") |
| **Extent** (not GPD) | A sharp slice of one piece | A photo covered by cardboard with a tiny peephole showing brown fur (dog, bear, or winter coat?); page 43 of a 120-page script |

**The C2 test:** *Can the consumer stop here and still hold something coherent on its own?*
If not, you have pagination or chunking — not progressive disclosure. (And when you sharpen the blurry dog photo, it must still be *the same dog*, never a cat — that is **True Coarsening**, Obligation `O-2`.)

### C3 — Scent (Visible choices and honest costs)
Drawing from Pirolli and Card's *Information Foraging Theory*, each layer must reveal **what lies beyond it** and **roughly what it costs** before the consumer spends anything.
- **Example:** A restaurant menu lists dishes *and* prices before you order. A table of contents lists chapter titles *and* page counts.
- **Without scent:** Faced with ten unlabeled doors, a consumer either guesses blindly or opens all ten — collapsing back into dumping everything.

### C4 — Demand (Advance only when asked)
Finer detail arrives only in response to an explicit signal of need — never on a timer, never automatically, and never invisibly.
- **A book waits for you; a movie does not.**
- **Who makes the demand is open:** It can be a human clicking, an LLM calling a tool, or a viewport host inferring zoom level (as in [`progressive-disclosure-timeseries`](../impl/python/packages/progressive-disclosure-timeseries/)). What matters to the core is that every transition is driven by an explicit `Demand`, never by an internal clock.

### C5 — Scarcity (Unneeded detail hurts)
Disclosure consumes a measurable resource (tokens, reading time, screen rows, latency, dollars). Imagine three bags for carrying 40 books to school:

| Bag | Form in GPD | Behavior | Software example |
|---|---|---|---|
| **Small rigid bag (holds 5)** | **Wall** | Hard limit — book #6 will not fit; exceeding it fails atomically | An LLM context window; fixed terminal/chart rows |
| **Huge heavy bag (holds 40, hurts your back)** | **Gradient** | Soft target — everything *fits*, yet every extra book slows you down; crossing is allowed and logged (`limit_crossed`) | A 1M-token LLM prompt where extra tokens cost money, add latency, miss KV caches, and dilute attention |
| **Weightless magic bag** | *(No scarcity)* | Extra detail costs nothing at all | A two-line poem — skip GPD and show everything |

**"It fits" is not the same as "it is free."** Even with massive context windows, gradient scarcity makes progressive disclosure valuable whenever unneeded material degrades cost, speed, or answer quality. To let the engine show prices on the Frontier and guarantee termination, every budget measure must be **comparable** (total order), **additive** (cost of a set = sum of unit costs), and **non-negative** (disclosing never creates budget).

**The C5 test:** *Take material the consumer did not need. Is it harmless or harmful?*
If it is harmless, there is no scarcity — show everything and skip the protocol.

### The 5-question GPD litmus test

Apply these five quick questions to check whether a workflow belongs in GPD:
1. **C1 (Strata):** *Can I produce a coarser version that is still useful, and say which version is coarser?*
2. **C2 (Sufficiency):** *Can I stop at this layer and still hold a coherent whole rather than an orphan slice?*
3. **C3 (Scent):** *Before asking for more, can I see what else exists and roughly what it will cost?*
4. **C4 (Demand):** *Did an explicit signal ask for this detail, rather than a timer or invisible background rule?*
5. **C5 (Scarcity):** *Does loading unneeded material make the outcome worse (fail a wall or hurt cost/quality)?*

---

## What progressive disclosure is *not*

| Technique | Why it differs |
|---|---|
| **Pagination** | Fails **C2** — page 7 is a fragment of extent, not a low-resolution whole. |
| **Lazy loading** | Fails **C3** & **C4** — designed to stay invisible; the consumer never chooses or sees a summary. |
| **Streaming / Progressive query processing** | Fails **C4** — time/throughput drives refinement rather than an explicit demand along a chosen branch. |
| **Summarization alone** | Fails **C3** & **C4** — a one-shot function, not a protocol. Add scent and a demand path to deeper strata and it becomes the *coarsening* step inside GPD. |
| **Caching** | Unrelated (**C1**) — trades latency for space without changing resolution. Combines freely with GPD outside the core. |
| **Faceted search / Filtering** | Complements GPD — narrows the candidate *set*, while GPD controls *resolution*. In GPD, search is carried explicitly via the `Search` demand (which populates the Frontier and spends zero budget). |

---

## Applied example: Progressive Disclosure Retrieval vs. Chunk RAG

Standard RAG cuts documents into fixed-size chunks and injects the top-*k* chunks into a prompt. That approach fails **C2** (a chunk is a fragment of extent) and creates five well-known headaches:

| Classic Chunk-RAG problem | How GPD solves it |
|---|---|
| **Chunks lack context** — chunk 7 starts mid-argument without its parent section. | Every stratum is a coherent whole (**C2**): document summary → section summaries → full section text. |
| ***k* is arbitrary** — why 10 chunks instead of 4 or 30? | The **budget** governs how much loads, not a magic constant (**C5**). |
| **The model can't see what missed the cutoff** — chunk 11 might hold the answer. | `Search` puts candidate titles + costs into the **Frontier** at zero budget cost (**C3**). |
| **Irrelevant chunks waste tokens.** | The agent only `Disclose`s what looks promising (**C4**) and can `Withdraw` dead ends to reclaim tokens. |
| **Long-context attention decay.** | Less noise enters the context, and everything inside was explicitly chosen. |

**Be honest about the trade-off:** Progressive disclosure retrieval requires multiple turns (extra latency and LLM calls) and upfront coarsening/summaries. For a tiny store where a single cheap lookup works, standard RAG is simpler and faster. GPD pays off when the corpus is much larger than the budget, wrong answers are costly, or you need auditable context management.

For a complete, non-code step-by-step trace of one retrieval session (412 policy documents, zero-cost `Search`, selective drill-down, atomic 400-token `wall` rejection, explicit `Withdraw`, and 29 replayable events), see [`retrieval-walkthrough.md`](retrieval-walkthrough.md).

---

## One vocabulary across four very different domains

GPD is *generalized* because the exact same core concepts fit text, numbers, pull-driven agents, and push-driven UIs with nothing left over and zero domain words inside the engine:

| Concept | Agent Skills & MCP Tools | Corpus Retrieval (RAG) | Time-Series Viewport Zoom | Stack-Trace Diagnostics |
|---|---|---|---|---|
| **`Unit`** | Skill index line, summary, `SKILL.md` body, or reference | Corpus target, document title, section summary, or paragraph | Numeric aggregate (`min`, `max`, `mean`, `n`) over a time bucket | Error headline, `+42 hidden frames` group, frame, or local vars |
| **`Strata`** | `index → summary → body → reference` | `corpus → document → section → text` | `day (1440m) → hour (60m) → 10m → 1m` | `headline → key frames → full trace → source` |
| **`scent` (on `Frontier`)** | 1-line capability description + token cost | Title, compressed summary/TOC cues, search rank + token cost | Bucket interval & `[min, max]` range + row cost | `"+42 frames in auth middleware"` + row cost |
| **`Demand` source** | Pull (`Disclose` / `Withdraw` by agent loop) | Pull (`Search` + `Disclose` / `Withdraw` by router) | **Push** (`ZoomHost` infers demands from pan/zoom viewport) | Pull (developer click or `--verbose` CLI flag) |
| **`Budget`** | `tokens` (`wall`) | `tokens` or `words` (`wall` or `gradient`) | `rows` (`wall`) | `rows` / reading attention (`gradient`) |
| **`Withdraw` needed?** | **Yes** — evict finished runbooks under token pressure | **Yes** — evict dead-end or duplicate passages | **Yes** — evict fine buckets panned outside the viewport | Optional |

---

## Failure modes the engine prevents

GPD names the failure modes that ad-hoc systems fall into so teams can diagnose them cleanly:

- **Dump** — Disclosing everything at once; scarcity is ignored.
- **Fragmentation** — Returning cut prefixes instead of coherent strata.
- **No scent** — Hiding what is available or what it costs, forcing blind expansion.
- **Cost cliff** — Advertising a cheap estimate whose true payload blows the budget (prevented by Obligation **O-3**).
- **False summary** — A finer stratum contradicting its coarser parent (prevented by Obligation **O-2**).
- **Silent withdrawal** — Dropping previously disclosed material without recording it or letting the consumer re-request it (prevented by explicit `Withdraw` events and `withdrawn` state).
- **Burial / Orphan** — Material stranded behind unreachable or unlabeled paths.

---

## Core concepts at a glance

- **Unit** — Smallest addressable item: `id`, `stratum`, opaque `scent`, `cost` per budget, `covers` (`complete`, `pending`, or `unbounded`), and opaque `payload`.
- **Material & `refines`** — A growing (never shrinking) DAG of units respecting the stratum order.
- **Budget** — A non-negative, additive measure with a `limit` and a `form` (`wall` or `gradient`).
- **Episode & State** — One session tracking `disclosed` (ordered, connected to roots), `withdrawn`, accepted `demands`, and `status` (`open`, `satisfied`, `exhausted`, or `complete`).
- **Frontier** — Derived read-only view of available next units (with scents and costs), active search targets, and budget headroom.
- **Event Log** — The exact sequence of events emitted by `open` and `apply`. Replaying it over the initial Material and limits deterministically reconstructs the Episode.

---

## Next steps

- Follow a complete non-code retrieval trace over 412 documents: [`retrieval-walkthrough.md`](retrieval-walkthrough.md)
- Explore the academic & open-source work GPD builds upon: [`prior-art.md`](prior-art.md)
- Read why v1's rules work this way (and open questions for v2): [`design-rationale.md`](design-rationale.md)
- Try it hands-on in Python: [`quickstart.md`](quickstart.md)
- Connect your own material: [`plugin-authors.md`](plugin-authors.md)
- Port the specification to another language (or with a coding agent): [`implementers.md`](implementers.md)
