# Documentation

Guides for **Generalized Progressive Disclosure**, organized by what you want to do.

| Goal | Guide |
|---|---|
| Understand the five conditions, failure modes, cross-domain mapping, and how GPD compares to chunk RAG | [`concepts.md`](concepts.md) |
| Walk step-by-step through one 412-document retrieval episode under a 400-token wall (no code required) | [`retrieval-walkthrough.md`](retrieval-walkthrough.md) |
| See the research & ecosystem work GPD builds upon (HCI, LoD graphics, Information Foraging, MCP, Agent Skills, tree-RAG) | [`prior-art.md`](prior-art.md) |
| Read the engineering rationale behind v1.0's rules and open design questions for v2 | [`design-rationale.md`](design-rationale.md) |
| Run the Python reference engine across documents, search, time series, and replay | [`quickstart.md`](quickstart.md) |
| Connect your own data source by writing a Material Provider, Selector, or Payload Source | [`plugin-authors.md`](plugin-authors.md) |
| Port the manifest to another language — by hand or with a coding agent | [`implementers.md`](implementers.md) |
| Read the exact normative rules (95 numbered statements in ASD-STE100) | [`../spec/manifest.md`](../spec/manifest.md) |

Every Python snippet in these guides and package READMEs is executed in continuous integration, and every JSON block is parsed and validated, so broken examples fail the build.
