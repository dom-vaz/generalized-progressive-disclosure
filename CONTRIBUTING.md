# Contributing to Generalized Progressive Disclosure

Thank you for checking out **Generalized Progressive Disclosure (GPD)**!

Version `1.0.0` is published as an open synthesis and a starting point — **critical feedback, counterexamples, domain plugins, benchmarks, and ports to other programming languages are warmly welcomed.**

---

## Ways to Contribute

### 1. Challenge the Model & Share Feedback (Issues & Discussions)
You do not need to write code to make a high-impact contribution:
- **Test the five conditions (`C1–C5`) against your system:** Have you built or seen a progressive disclosure workflow where one of the conditions is too strict, underspecified, or missing a nuance?
- **Weigh in on open v2 questions:** See [Design Rationale & Open Questions (`docs/design-rationale.md`)](docs/design-rationale.md#2-known-v1-limits--open-questions-for-v2-feedback-welcome) — especially Frontier routing-token accounting, replacement strata, post-fetch cost reconciliation, and concurrent episodes.
- **Suggest missing prior art:** Help keep [`docs/prior-art.md`](docs/prior-art.md) fair, thorough, and up to date.

### 2. Port the Engine to Another Language (By Hand or With a Coding Agent)
GPD was designed so any engineer — or coding agent — can build a verified implementation in Rust, TypeScript, Go, Java, C#, Swift, Kotlin, or C++ strictly from [`spec/`](spec/):
1. Follow [`docs/implementers.md`](docs/implementers.md) (which includes a ready-to-paste coding-agent prompt and the `stdin`/`stdout` JSON-lines adapter protocol).
2. Verify your implementation locally with the black-box conformance runner:
   ```bash
   uv run tools/conformance-runner/runner.py run -- <your-adapter-command>
   ```
3. Once your implementation passes `declaration: ok` and `42 passed, 0 failed`, open an Issue or Pull Request! External language implementations passing `42/42` are very welcome to be linked in the main [`README.md`](README.md).

### 3. Build Domain Plugins, Host Policies, or Benchmarks
- Connect real data sources (MCP tool catalogs, `SKILL.md` directories, vector/hybrid search stores, AST code explorers, trace viewers, UI components) via the three plugin seams documented in [`docs/plugin-authors.md`](docs/plugin-authors.md).
- Keep the zero-dependency core untouched: if a domain seems to require a core change, open an Issue first so we can evaluate whether it exposes a specification gap.

---

## Repository & Specification Rules

If you open a Pull Request against this repository, please keep three checks in mind:

1. **Run the verification suites locally:**
   ```bash
   # 1. Spec self-check & 100% normative statement coverage
   uv run tools/conformance-runner/runner.py self-check
   uv run tools/conformance-runner/runner.py coverage

   # 2. Python reference engine, plugins, strict mypy, ruff, and doc-sample execution
   cd impl/python
   uv run ruff check .
   uv run ruff format --check .
   uv run mypy
   uv run pytest -q

   # 3. Offline retrieval benchmark tests
   cd ../../benchmarks/retrieval
   uv run ruff check .
   uv run ruff format --check .
   uv run pytest -q
   ```
2. **Documentation code blocks are executed in CI:** Every `python` block in `README.md`, `docs/*.md`, and package `README.md`s runs in `test_docs.py`, and every `json` block is parsed.
3. **Modifying [`spec/`](spec/) (`[M10.3]` & Language Rule):**
   - Use **US English** across the repository.
   - [`spec/manifest.md`](spec/manifest.md) and [`spec/conformance/README.md`](spec/conformance/README.md) are written strictly in **ASD-STE100 Simplified Technical English (Issue 8)** so every normative statement has a single unambiguous reading for humans and coding agents. User-facing guides in `README.md` and `docs/` use natural US technical English.
   - Per `[M10.3]`, any normative amendment to `spec/manifest.md` must cite affected `[Mn.m]` identifiers, update `spec/conformance/` cases in the same change, and record its rationale in `docs/design-rationale.md` and `spec/CHANGELOG.md` (respecting semantic versioning under `[M10.1]`).

---

## License

By submitting a contribution to this repository, you agree that your contribution will be licensed under the **Apache License, Version 2.0** (see [`LICENSE`](LICENSE), Section 5).
