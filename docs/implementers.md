# Implementing the Manifest (By Hand or With a Coding Agent)

This guide is for anyone building a new implementation of **Generalized Progressive Disclosure** in another language — Rust, Go, TypeScript, Java, C#, Swift, or anything else.

A core design goal of this project is that **you can implement the entire engine from [`spec/`](../spec/) alone**, without reading the Python code and without asking the authors a single question. It is equally designed so you can **point a coding agent at `spec/`** and let it build and self-verify an implementation in a closed loop against the conformance runner.

This guide adds no normative rules. Wherever it disagrees with [`spec/manifest.md`](../spec/manifest.md), the manifest wins.

---

## 1. Implementing with a coding agent

Generalized Progressive Disclosure was intentionally engineered to work well with coding agents:

- **[`spec/manifest.md`](../spec/manifest.md)** is written in **ASD-STE100 Simplified Technical English** with 95 numbered rules (`[M1.1]–[M10.4]`) — removing syntactic ambiguity that trips up both humans and LLMs.
- **[`spec/schemas/`](../spec/schemas/)** defines exact JSON Schema (2020-12) shapes for `Material`, `Demand`, `Event`, and `Declaration`.
- **[`spec/conformance/`](../spec/conformance/)** provides 42 data-only JSON test cases plus a black-box stdio JSON-lines runner (`tools/conformance-runner/runner.py`) with an independent invariant checker.

That gives a coding agent a tight, unambiguous feedback loop: **read `spec/` → implement core + adapter → run `runner.py` → fix every failing case until 42/42 pass**.

### Suggested starter prompt for a coding agent

```text
Implement the Generalized Progressive Disclosure engine in <LANGUAGE> strictly from `spec/`.

Read these files first:
1. `spec/manifest.md` (the 95 normative rules; follow every MUST/MUST NOT exactly)
2. `spec/schemas/*.json` (exact data shapes)
3. `spec/conformance/README.md` (the black-box stdio JSON-lines adapter protocol)
4. `docs/implementers.md` (architecture tips and common pitfalls)

Deliverables:
1. A clean, idiomatic <LANGUAGE> core library implementing `open`, `apply`, `frontier`,
   and Event Log replay (`M5.3`), with no I/O in the core.
2. A small conformance adapter CLI speaking the JSON-lines protocol on stdin/stdout.
3. Run `uv run tools/conformance-runner/runner.py run -- <your-adapter-cmd>` and iterate
   until the declaration check passes and all 42 of 42 conformance cases pass with 0 failures.
```

Because `runner.py` prints the exact case ID and the first diverging event on any mismatch, most coding agents converge on 42/42 quickly once the adapter is wired up.

---

## 2. What to read

| File | Why |
|---|---|
| [`spec/manifest.md`](../spec/manifest.md) | The normative specification. [Section 3](../spec/manifest.md#3-data-model) data model, [Section 4](../spec/manifest.md#4-operations) operations, [Section 5](../spec/manifest.md#5-events) events, [Section 6](../spec/manifest.md#6-plug-ins-and-seams) seams, [Section 8](../spec/manifest.md#8-conformance) conformance. [Annex A.2](../spec/manifest.md#a2-notes-on-rules-that-are-easy-to-misread) highlights rules people often misread. |
| [`spec/conformance/README.md`](../spec/conformance/README.md) | Adapter protocol, comparison rules, invariant checker rules, and obligation templates. |
| [`spec/schemas/`](../spec/schemas/) | JSON Schemas for `Material`, `Demand`, `Event`, and conformance `Declaration`. |

Those files under `spec/` are completely self-contained — you do **not** need to read the Python reference implementation or any other directory to implement the manifest.

---

## 3. Recommended architecture (Sans-I/O state machine)

The manifest specifies states, transitions, and data — not a calling convention ([M1.3](../spec/manifest.md)).

The Python reference implementation writes the core as a pure **Sans-I/O generator** that *yields* plugin requests (`extend`, `search`) and resumes when given the reply. Both `Episode` (sync) and `AsyncEpisode` (async) drive that single generator, so:
- the core does zero I/O;
- sync and async surfaces can never drift apart;
- unit testing the state machine requires no mocks or event loops.

In other languages, use whatever matches this cleanly:
- **Rust / Go / Java / C#:** an explicit step state machine (`enum Step { NeedExtend(Unit), NeedSearch(Target, Query, usize), Done(Vec<Event>) }`) or callback-driven stepper.
- **TypeScript / JS / Kotlin:** a generator function or explicit request-yielding state machine.

Keep all state inside `Episode` ([M3.27](../spec/manifest.md)). Derive `Frontier` ([M3.30](../spec/manifest.md)) and `spent` ([M3.25](../spec/manifest.md)) from `disclosed` rather than maintaining drift-prone caches (especially important if your budget measure uses floating-point numbers).

---

## 4. Suggested build order

1. **Data model & initial validation ([Section 3](../spec/manifest.md#3-data-model)):** Parse `Material` from `material.schema.json` and validate M3.1–M3.10 and M3.17. Implement `open` refusal `invalid-material` first (five conformance cases test it).
2. **`open` ([Section 4.1](../spec/manifest.md#41-openm-limits)):** Disclose roots in declared order, buffer and validate `extend` for pending roots, emit `material_extended`, `episode_opened`, gradient `limit_crossed`, and `check_stop`.
3. **`disclose` without extensions ([Section 4.2.1](../spec/manifest.md#421-disclose)), `withdraw` ([Section 4.2.2](../spec/manifest.md#422-withdraw)), and `close` ([Section 4.2.4](../spec/manifest.md#424-close)).**
4. **Buffered extensions:** Validate each extension against the Material plus already-buffered extensions; commit only if all succeed.
5. **`search` ([Section 4.2.3](../spec/manifest.md#423-search)):** Both `disclose=false` and `disclose=true` (remembering to extend pending hits).
6. **Stop conditions ([Section 4.4](../spec/manifest.md#44-check_stope)):** `complete` and the three-part `exhausted` rule.
7. **Adapter + conformance suite:** Wire up the JSON-lines adapter (section 5 below) and run `runner.py`.

---

## 5. The conformance adapter protocol

Your adapter is a small CLI reading one JSON message per line from `stdin` and writing one JSON reply per line to `stdout`. The Python adapter is ~150 lines, mostly scripted plugin wrappers.

Below is a complete protocol session (lines starting with `"cmd"` are sent by the runner; the others are your adapter's replies):

```json
{"cmd": "hello"}
{"declaration": {"manifest_version": "1.0.0", "implementation": {"name": "my-impl", "version": "1.0.0", "language": "rust"}, "names": {"Unit": "Unit", "Stratum": "Stratum", "Material": "Material", "refines": "refines", "Budget": "Budget", "Demand": "Demand", "State": "State", "Episode": "Episode", "Frontier": "Frontier", "Selector": "Selector"}, "obligations": [], "suite_result": {"suite_version": "1.0.0", "passed": 0, "failed": 0}}}
{"cmd": "load", "case_id": "disclose-basic", "material": {"strata": {"ids": ["S0", "S1"], "finer_than": [["S1", "S0"]]}, "budgets": [{"id": "tokens", "measure": "tokens", "form": "wall"}], "units": [{"id": "r", "stratum": "S0", "scent": "r", "cost": {"tokens": {"estimate": 10, "tolerance": 0}}, "covers": "complete"}, {"id": "a", "stratum": "S1", "scent": "a", "cost": {"tokens": {"estimate": 20, "tolerance": 0}}, "covers": "complete"}], "edges": [["a", "r"]]}, "limits": {"tokens": 200}, "plugins": {}}
{"ok": true}
{"cmd": "open"}
{"events": [{"event": "episode_opened", "roots": ["r"], "spent": {"tokens": 10}}]}
{"cmd": "apply", "demand": {"kind": "disclose", "units": ["a"]}}
{"events": [{"event": "demand_accepted", "demand": {"kind": "disclose", "units": ["a"]}}, {"event": "unit_disclosed", "unit": "a", "spent": {"tokens": 30}}, {"event": "episode_stopped", "status": "complete"}]}
{"cmd": "bye"}
{"ok": true}
```

From the `plugins` object in `load`, build **scripted plugins**:
- `extend`: a per-unit FIFO queue of replies (`{units, edges}` or `{"fail": true}`).
- `search`: a single FIFO queue of replies (`{hits, edges}` or `{"fail": true}`).
- `selector`: boolean (`false` by default; when `false`, `search` must reject with `no-selector`).

Run the suite from the repository root:

```bash
uv run tools/conformance-runner/runner.py run -- ./my-adapter
uv run tools/conformance-runner/runner.py obligations -- ./my-adapter
```

---

## 6. Twenty rules that are easy to misread

Every item below tripped up either the conformance suite, the Python reference implementation, or the spec authors themselves. Read the cited manifest statement in full, not just this table:

| Rule | Statement | Pitfall to avoid |
|---|---|---|
| Wall check sums the **entire set** `U` | M4.13 | Checking a running total and accepting a prefix. Demands are atomic (M4.10). |
| Extensions are **buffered** before commit | M4.14 | Committing the first extension of a batch when the second fails. |
| Failed extensions leave the unit `pending` | M6.10 | Marking a failed unit as extended; a later demand must request `extend` again. |
| Exact **rejection reason precedence** | M4.29 | For `disclose`: per ID in order `unknown-unit` then `not-available`; then `wall`; then extensions. |
| `search(disclose=true)` also **extends pending hits** | M4.22, M4.23 | Disclosing a pending hit without extending it, breaking frontier completeness. |
| `search` emits `material_extended` **even with 0 new hits** | M4.23 | Skipping `material_extended` when every returned hit already exists in Material. |
| `search` drops existing hits **and their edges** | M4.21 | Keeping edges of dropped hits, which would add edges to existing units. |
| Every unit from `extend(u)` must **refine `u`** | M6.10 | Accepting new units that only refine some other existing unit. |
| Finer end of every new edge must be a **new** unit | M3.14 | Letting an extension attach a new parent to an existing unit. |
| Roots sit at a **coarsest** stratum | M3.2, M3.9 | Confusing "minimal" under "is finer than" (which is finest, not coarsest). |
| `disclosed` is **connected**, not a full down-set | M3.23 | Requiring *all* parents of a multi-parent unit to be disclosed (one suffices, M3.28). |
| `withdraw` **cascades along chains** | M4.17 | Withdrawing only named units, or dropping a multi-parent child that still has another disclosed parent. |
| Cascade order is **most recently disclosed first** | M4.17, M3.21 | Using Material order or host list order; re-disclosing a withdrawn unit moves it to the end. |
| Withdrawing an unknown ID returns `not-disclosed` | M4.29 | Returning `unknown-unit` instead of `not-disclosed`. |
| `exhausted` requires **three** conditions | M4.27 | Forgetting "no search target is disclosed" — without it, corpus episodes exhaust at `open`. |
| `limit_crossed` is for **gradient** budgets only, in declared order | M4.15 | Emitting crossings for walls, or emitting in hash-map iteration order. |
| `material_extended` precedes `demand_accepted` | M5.2 | Emitting `demand_accepted` first (an extension can still fail). |
| `Material` passed to `open` is **a value** | M3.16 | Mutating a shared `Material` across two `Episode`s, breaking replay. |
| Replay needs the **entire Event Log** | M5.3 | Dropping `unit_disclosed` events breaks replay when `search(disclose=true)` re-discloses an existing hit. |
| `Frontier` is a **set** | M3.30 | Depending on Frontier ordering; the suite compares it as a set. |

---

## 7. Conformance declaration & versioning

Your `hello` reply returns a declaration validated against [`declaration.schema.json`](../spec/schemas/declaration.schema.json):

```json
{
  "manifest_version": "1.0.0",
  "implementation": {"name": "my-impl", "version": "1.0.0", "language": "rust"},
  "names": {
    "Unit": "Unit",
    "Stratum": "Level",
    "Material": "Material",
    "refines": "refines",
    "Budget": "Budget",
    "Demand": "Demand",
    "State": "State",
    "Episode": "Episode",
    "Frontier": "Frontier",
    "Selector": "Selector"
  },
  "obligations": [
    {
      "plugin": "my-provider",
      "obligation": "O-3",
      "claimed": true,
      "oracle": "tiktoken cl100k_base",
      "result": "pass"
    },
    {
      "plugin": "my-provider",
      "obligation": "O-2",
      "claimed": true,
      "oracle": "none",
      "result": "not-tested"
    }
  ],
  "suite_result": {"suite_version": "1.0.0", "passed": 42, "failed": 0}
}
```

- **Normative names ([M2.1](../spec/manifest.md)):** Use the normative names with your language's casing conventions, or supply a complete one-to-one mapping in `names` (like `"Stratum": "Level"` above).
- **Major version alignment ([M8.5](../spec/manifest.md)):** Your implementation's major version must match `manifest_version`'s major version (`1.x.y` implements manifest `1.*`). Minor and patch versions move independently.
- **`suite_result` during `hello` vs. published declaration:** During a live `runner.py run` handshake, `hello` happens before the cases execute, so returning `"passed": 0, "failed": 0` (as in [Section 5](#5-the-conformance-adapter-protocol) above) is valid; in a published static conformance declaration, record the final `"passed": 42, "failed": 0` count.

---

## 8. Permitted variance

Across conformant implementations, **only four things may differ** ([M9.1](../spec/manifest.md)):
1. The concrete type of a unit `id` (any comparable, serializable value).
2. The iteration order of units inside a `Frontier`.
3. Human-readable rejection text (never the normative reason code).
4. Plugin replies (which are inputs recorded in the Event Log).

Everything else — every event, its order, and every field — must match identically.
