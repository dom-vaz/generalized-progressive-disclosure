# Prior Art & Intellectual Lineage

**Generalized Progressive Disclosure (GPD)** does not claim to invent layered information delivery from scratch. Across human-computer interaction, computer graphics, cognitive science, optimization theory, and modern AI engineering, researchers and practitioners have arrived at pieces of this pattern independently for decades.

GPD is **one unified take** on connecting those threads into a single, domain-agnostic protocol specification ([`spec/manifest.md`](../spec/manifest.md)) and black-box conformance suite ([`spec/conformance/`](../spec/conformance/)). This document records the foundational work GPD builds upon, how it relates to contemporary projects and papers, and where it sits in the ecosystem.

---

## 1. Six Foundational Roots

Each of GPD's five conditions (**C1–C5**) and plugin obligations (**O-1–O-4**) comes directly from an established discipline:

| Field | Key Sources | What GPD Adopts | What GPD Deliberately Leaves Out |
|---|---|---|---|
| **Human-Computer Interaction** | Carroll & Carrithers, *"Training Wheels in a User Interface"* (1984); Nielsen Norman Group, *"Progressive Disclosure"* | The name *progressive disclosure*, cognitive load framing, and the quality criteria for evaluating layered views. | UI-specific widget rules — GPD treats the consumer abstractly (a human, a viewport controller, or an LLM agent). |
| **Multiresolution Representation & Computer Graphics** | Clark, *"Hierarchical Geometric Models for Visible Surface Algorithms"* (1976); Williams, *"Pyramidal Parametrics"* / mipmaps (1983) | **Condition C2 (Sufficiency):** coarsening along an axis of **resolution** (a complete low-fidelity whole) rather than cutting along **extent** (a sharp fragment). | Continuous spatial geometry assumptions — GPD generalizes strata to any finite partial order (`[M3.1]`). |
| **Information Foraging Theory** | Pirolli & Card, *"Information Foraging"* (*Psychological Review*, 1999) | **Condition C3 (Scent):** proximal cues (`scent` + `cost`) exposed on the `Frontier` so a consumer can judge value and price before spending budget. | Optimal-forager utility equations — the GPD core makes zero assumptions about *how* the consumer scores scents. |
| **Pedagogy** | Bruner, *The Process of Education* / spiral curriculum (1960); Wood, Bruner & Ross, scaffolding (1976) | **Obligation O-2 (True Coarsening):** a finer layer adds precision or exceptions without contradicting its coarser parent. | Linear learning progression — consumers in GPD may jump across branches, stop early, or `Withdraw` material. |
| **Anytime Algorithms & Budgeted Selection** | Dean & Boddy (1988); Zilberstein (1996); Lin & Bilmes, submodular budgeted summarization (2010); Precedence-Constrained Knapsack | **Condition C5 (Scarcity):** comparable, additive, non-negative budgets (`[M3.17]`) governed over a partial order with explicit precedence. | Offline closed-form optimization — GPD is an interactive, stateful multi-turn protocol with dynamic `Search` and `Withdraw`. |
| **LLM Context Engineering** | Modern tool discovery, skill loaders, and hierarchical retrieval (2024–2026) | Hard token **walls**, machine consumers, lazy `Material` growth, and explicit non-silent **eviction** (`Withdraw`). | Hardcoding text, tokens, or prompts into the engine — payloads and scents remain completely opaque (`[M3.4]`). |

---

## 2. Contemporary Ecosystem & Research Landscape (2024–2026)

Between 2024 and late 2026, progressive disclosure became a central theme in AI systems engineering. Existing work clusters into three categories — **all complementary to GPD rather than redundant with it**:

### A. Agent Protocols, Skill Specs & Context Provenance

| Project / Specification | What It Does | Relationship to GPD |
|---|---|---|
| **[MCP `progressive-disclosure-wg`](https://github.com/modelcontextprotocol/progressive-disclosure-wg)** & **SEP-1888** | Official Model Context Protocol working group exploring deferred discovery and hierarchical grouping for MCP `Tools`, `Resources`, `Prompts`, and `Tasks`. | **Domain instance.** Scoped specifically to MCP primitives. An MCP gateway or client can use a GPD engine underneath to manage multi-level primitive disclosure, hard token walls, cascading eviction, and deterministic session replay. |
| **[Agent Skills (`agentskills.io`)](https://agentskills.io/)** | Open specification (under the Linux Foundation's Agentic AI Foundation) defining a 3-tier filesystem convention: YAML frontmatter → `SKILL.md` body → `scripts/` & `references/`. | **Domain instance.** Fixes three tiers for filesystem skill bundles without specifying a budget ledger, eviction state machine, or conformance suite. [`agent_skills_demo.py`](../impl/python/examples/agent_skills_demo.py) models this pattern directly on the GPD core. |
| **[Agent Context Distribution Protocol (ACDP)](https://github.com/agentcontextdistributionprotocol)** | RFC-driven protocol with conformance packs for publishing and cryptographically verifying immutable agent context packages (Ed25519 + JCS + DIDs). | **Orthogonal layer.** Solves *trust, signing, and distribution* of context artifacts. ACDP-verified artifacts can sit cleanly behind a GPD `Material Provider` and `Payload Source`. |
| **[IETF `draft-farley-acta-knowledge-units`](https://datatracker.ietf.org/doc/draft-farley-acta-knowledge-units/)** | Internet-Draft structuring deliberation outputs into `L0`, `L1`, `L2` tiers. | **Message format.** Defines a tiered wire payload for one application rather than a general stateful disclosure engine. |

### B. Hierarchical, Vectorless & Multi-Resolution Retrieval

| System / Paper | What It Does | Relationship to GPD |
|---|---|---|
| **[PageIndex (`VectifyAI/PageIndex`)](https://github.com/VectifyAI/PageIndex)** | Vectorless, reasoning-based RAG that builds a hierarchical Table-of-Contents JSON tree with section summaries and lets an LLM traverse node IDs before fetching text. | **Concrete `Material Provider + Host` for documents.** GPD formalizes the state machine underneath this style of traversal — adding multi-document `Search` targets, hard budget walls, explicit `Withdraw` eviction, and deterministic replay (as demonstrated in [`benchmarks/retrieval/`](../benchmarks/retrieval/)). |
| **[RAPTOR](https://arxiv.org/abs/2401.18059)** (Sarthi et al., 2024), **TreeRAG**, **HiRAG**, & **LlamaIndex Parent-Document Retrieval** | Recursive abstractive clustering trees, bidirectional tree chunking, and hierarchical knowledge-graph summaries for RAG. | **Coarsening & indexing strategies.** These methods construct multi-resolution trees (solving *how to coarsen*), which can plug directly into GPD's `Material Provider` and `Selector` seams. |
| **Progressive Query Processing & [ProgressiVis](https://arxiv.org/abs/1607.05162)** | Database and visual-analytics engines that refine approximate answers continuously until a time or error bound. | **Closest non-LLM neighbor.** Satisfies C1, C2, and C5, but intentionally differs on **C4 (Demand)**: a clock drives refinement across the query rather than explicit consumer demands down chosen branches. |
| **Point-solution code & file explorers** (e.g., [`Semantic-Infrastructure-Lab/reveal`](https://github.com/Semantic-Infrastructure-Lab/reveal)) | CLI/agent tools for inspecting codebases layer by layer (outline → signatures → bodies). | **Single-domain tools.** Great practical implementations of progressive code inspection; GPD provides the language-independent engine specification and budget model underneath such tools. |

### C. Empirical & Algorithmic Research on Agent Foraging and Budgets

Recent research optimizes *how an LLM agent decides what to read next* — i.e., the **Host policy** driving a disclosure engine:

- **"Is Progressive Disclosure All You Need for Long-Context Agents?"** (He et al., July 2026, [`arXiv:2607.17598`](https://arxiv.org/abs/2607.17598)): Controlled empirical study showing two key results that directly shaped our [QASPER benchmark](../benchmarks/retrieval/REPORT.md): (1) progressive disclosure yields modest accuracy deltas on a single short document that already fits cleanly, but pulls decisively ahead at **multi-document corpus scale**; and (2) over-nesting routing layers can hurt accuracy if scents are lossy (*"progressive disclosure buys context, not intelligence"*).
- **InForage — "Scent of Knowledge: Optimizing Search-Enhanced Reasoning with Information Foraging"** (Qian & Liu, NeurIPS 2025, [`arXiv:2505.09316`](https://arxiv.org/abs/2505.09316)): Reinforcement-learning framework training LLM agents to follow information scent dynamically.
- **Inference-Time Budget Control & Execution-Aware Search** — Fang et al. ([`arXiv:2605.05701`](https://arxiv.org/abs/2605.05701), Value-of-Information dual budget control), **Lookahead-R** (Wu et al., ICMR 2026), **"Budget-Constrained Agentic LLM Search"** ([`arXiv:2603.08877`](https://arxiv.org/abs/2603.08877)), and the **Agent Skills Survey** ([`arXiv:2602.12430`](https://arxiv.org/abs/2602.12430)).

**How GPD complements this research:** Papers like *InForage* and *VOI Budget Control* optimize the **decision policy** (the *forager*). GPD specifies the **deterministic environment and budget contract** (the *Frontier*, *Ledger*, *cascading Withdraw*, *Obligations*, and *replayable Event Log*) that any heuristic, RL policy, or decision model (such as `gemini-decision-2`) can drive without reinventing state invariants.

---

## 3. Specification & Conformance Process Inspiration

GPD's verification architecture borrows directly from proven open standards:

- **[CommonMark](https://spec.commonmark.org/):** Tight coupling between unambiguous normative prose and executable conformance examples.
- **[JSON Schema](https://json-schema.org/) + [Bowtie](https://bowtie.report/):** Machine-readable schemas paired with a language-neutral `stdin`/`stdout` JSON-lines harness protocol — the direct inspiration for [`tools/conformance-runner/runner.py`](../tools/conformance-runner/runner.py).
- **[ASD-STE100 Simplified Technical English](https://www.asd-ste100.org/):** Aerospace maintenance specification standard ("one word, one meaning", bounded sentence structure) applied strictly to [`spec/`](../spec/) so both human engineers and coding agents parse every normative rule identically.

---

## 4. Missing Something? Help Improve This Map

Because progressive disclosure spans UX, graphics, databases, information retrieval, and agentic AI, adjacent work appears constantly. If we missed a paper, standard, or open-source project that should be credited or compared here — or if an empirical finding challenges one of GPD's five conditions — please open an Issue or Discussion!
