# Applied Walkthrough: One Retrieval Episode Over 412 Documents

This guide traces a single **Progressive Disclosure Retrieval** episode step by step — the same scenario animated in Act IV of the explainer video and encoded normatively in [`spec/conformance/cases/retrieval-episode.json`](../spec/conformance/cases/retrieval-episode.json).

No code is required to follow the trace below (a runnable 15-line Python verification snippet is included at the bottom).

---

## 1. The Scenario

A user asks an AI assistant:

> *"What is our refund policy for digital goods?"*

Behind the assistant (**the Host**) sit **412 company policy documents** guarded by a strict **400-token `wall` budget** for disclosed context.

If the system tried to list all 412 document titles as roots at `open` (`412 × 10 = 4,120 tokens`), it would blow the 400-token wall before reading a single word. If it instead sliced all 412 documents into fixed 400-token RAG chunks and dumped top-10 (`4,000 tokens`), it would either exceed the budget by 10× or hand over one isolated fragment missing exceptions and subscription rules.

Instead, the domain plugins organize the store into four **strata** from coarse to fine:

| Stratum | What a Unit Represents | `scent` (shown free on Frontier) | `payload` (loaded on `Disclose`) | Token `cost` |
|---|---|---|---|---:|
| **`S-1` (`corpus`)** | The entire policy archive | `"412 policy documents. Search to see candidates."` | *(none — search target)* | `0` |
| **`S0` (`title`)** | One candidate document | Document title (+ search rank) | Document title & metadata | `10` |
| **`S1` (`section`)** | One section inside a document | Section heading | Concise 2-sentence section summary | `30` |
| **`S2` (`text`)** | Full verbatim text of a section | `"full text, ~n words"` | Complete section text | `90–150` |

---

## 2. The Ten-Step Episode Trace

### Step 0 — `open(M₀, limits={"tokens": 400})` (`[M4.3]–[M4.7]`)
- **Initial Material `M₀`:** One root unit `policies` at `S-1` with `cost = 0` and `covers = "unbounded"`.
- **What the engine does:** Validates `M₀`, discloses `policies`, does *not* call `extend` because `policies` is `unbounded` (`[M4.6]`), emits `episode_opened(["policies"], spent={"tokens": 0})`, and checks stop rules (`status` remains `"open"` because an active search target prevents `exhausted`, `[M4.27]`).
- **Budget:** **`0 / 400`** tokens (`headroom = 400`).
- **Frontier:** `available = ∅`, `search_targets = [policies]`. The host sees that 412 documents sit behind `policies` and must be queried via `Search` (**C3 Scent**).

### Demand 1 — Zero-Cost `Search(target="policies", query="refund policy digital goods", count=4)` (`[M4.19]–[M4.23]`)
- **Selector reply:** Returns 4 candidate document units at `S0` (`covers = "pending"`, `cost = 10` each):
  - `d1` (*Refund policy*)
  - `d2` (*Shipping policy*)
  - `d3` (*Digital goods terms*)
  - `d4` (*Privacy policy*)
- **Events emitted:** `material_extended([d1, d2, d3, d4])` → `demand_accepted`.
- **Budget:** Still **`0 / 400`** tokens! `Search` with `disclose = false` populates the menu without spending a single token of disclosed context.

### Demand 2 — Selective Title `Disclose(["d1", "d3"])` (`[M4.12]–[M4.15]`)
- Reading the four scents on the Frontier, the host ignores *Shipping* (`d2`) and *Privacy* (`d4`) and discloses only `d1` and `d3` (`+10 + 10 = 20 ≤ 400`).
- Because `d1` and `d3` have `covers = "pending"`, the engine calls `provider.extend(d1)` and `provider.extend(d3)` *before* committing:
  - `d1` extends into `d1.a` (*Physical goods*, 30), `d1.b` (*Digital goods*, 30), `d1.c` (*Exceptions*, 30).
  - `d3` extends into `d3.a` (*Licenses*, 30), `d3.b` (*Refunds*, 30).
- **Events emitted:** `material_extended` ×2 → `demand_accepted` → `unit_disclosed(d1, 10)` → `unit_disclosed(d3, 20)`.
- **Budget:** **`20 / 400`** tokens (`headroom = 380`).

### Demand 3 — Section Summary `Disclose(["d1.b", "d3.b"])`
- Out of five section headings now visible on the Frontier, the host drills into the two relevant ones (`20 + 30 + 30 = 80 ≤ 400`).
- Lazy extensions add their leaf text units to the Frontier: `d1.b.txt` (`cost = 150`, `complete`) and `d3.b.txt` (`cost = 120`, `complete`).
- **Outside the core:** The host fetches the two 2-sentence section summaries from the `Payload Source`. `d1.b` states that digital goods have a 14-day refund window *subject to conditions* — so the host needs the verbatim text.
- **Budget:** **`80 / 400`** tokens (`headroom = 320`).

### Demands 4 & 5 — Leaf Full-Text `Disclose(["d1.b.txt"])` and `Disclose(["d3.b.txt"])`
- Both units have `covers = "complete"`, so no plugin calls are needed.
- Demand 4 spends `+150` (`230 / 400`); Demand 5 spends `+120` (**`350 / 400`**, `headroom = 50`).
- **Outside the core:** Reading both payloads, the host notices `d3.b.txt` merely repeats `d1.b.txt`, and wants to check `d1.c` (*Exceptions*, 30) plus `d1.a` (*Physical goods*, 30) for contrast.

### Demand 6 — Atomic Wall Rejection: `Disclose(["d1.c", "d1.a"])` (`[M4.10]`, `[M4.13]`)
- **Wall check:** `350 + 30 + 30 = 410 > 400`!
- Even though `d1.c` alone (`380 ≤ 400`) would have fit, **every GPD demand is all-or-nothing (`[M4.10]`)**.
- **Events emitted:** `demand_rejected(reason="wall")`. Neither unit is extended or disclosed; state remains untouched at **`350 / 400`**.

### Demand 7 — Explicit Eviction: `Withdraw(["d3.b.txt"])` (`[M4.16]–[M4.18]`)
- Instead of silently truncating old prompt text, the host explicitly withdraws the redundant `d3.b.txt` leaf (`-120` tokens).
- **Events emitted:** `demand_accepted` → `unit_withdrawn("d3.b.txt", spent={"tokens": 230})`.
- `d3.b.txt` moves into `state.withdrawn` and immediately reappears on the Frontier so it can never vanish in secret (**Invariant I-6**).
- **Budget:** **`230 / 400`** tokens (`headroom = 170`).

### Demand 8 — Drill Into Exceptions: `Disclose(["d1.c"])`
- `230 + 30 = 260 ≤ 400`. `d1.c` lazily extends its leaf `d1.c.txt` (`cost = 90`) onto the Frontier and discloses the *Exceptions* summary.
- **Outside the core:** The *Exceptions* summary mentions special rules for *subscriptions*!
- **Budget:** **`260 / 400`** tokens (`headroom = 140`).

### Demand 9 — Mid-Episode Search-and-Disclose: `Search("policies", "subscription refund", count=2, disclose=True)` (`[M4.22]`, `[M4.23]`)
- Without losing its current state, the host searches the corpus a second time with `disclose = true`.
- The `Selector` returns `d7` (*Subscription terms*, `cost = 10`, `pending`) and `d1` (*Refund policy*, already in `Material` and already `disclosed`).
- Following `[M4.21]–[M4.23]`, the engine drops the duplicate `d1`, checks the wall for `U′ = ["d7"]` (`260 + 10 = 270 ≤ 400`), buffers `extend(d7)` (`d7.a` *Cancellation*, `d7.b` *Refunds*), and commits everything in one atomic step.
- **Budget:** **`270 / 400`** tokens (`headroom = 130`).

### Demand 10 — `Close()` (`[M4.24]`)
- Satisfied that it has complete, non-contradictory evidence to answer the user accurately, the host issues `Close()`.
- **Events emitted:** `demand_accepted` → `episode_stopped("satisfied")`.

---

## 3. Final Ledger & Takeaway

| Metric | Outcome |
|---|---|
| **Final `status`** | `satisfied` |
| **Final `spent` / `limit`** | **`270 / 400` tokens** (`130` headroom remaining) |
| **Units in `state.disclosed`** | `policies` (0), `d1` (10), `d3` (10), `d1.b` (30), `d3.b` (30), `d1.b.txt` (150), `d1.c` (30), `d7` (10) |
| **Units in `state.withdrawn`** | `d3.b.txt` (120 reclaimed cleanly) |
| **Corpus footprint** | Touched 7 titles, 3 section summaries, and 1 full text — **405 of 412 documents never loaded** |
| **Auditability** | **29 normative events** in the Event Log, 100% deterministically replayable (`[M5.3]`) |

---

## 4. Verify This Exact Episode in Python

Because this walkthrough is part of the normative conformance suite (`retrieval-episode.json`), you can execute and replay all 29 events directly against the reference engine:

```python
import json
import pathlib

from progressive_disclosure import Episode, codec

case_path = next(
    p
    for p in (
        pathlib.Path("spec/conformance/cases/retrieval-episode.json"),
        pathlib.Path("../../spec/conformance/cases/retrieval-episode.json"),
    )
    if p.exists()
)
case = json.loads(case_path.read_text())

initial_material = codec.material_from_json(case["material"])
all_events = [
    codec.event_from_json(ev)
    for block in [case["open"], *case["steps"]]
    for ev in block.get("events", [])
]

# Reconstruct the entire 10-demand episode strictly from M0, limits, and the 29 recorded events:
rebuilt = Episode.replay(initial_material, case["limits"], all_events)
assert rebuilt.status == "satisfied"
assert rebuilt.frontier().budgets["tokens"].spent == 270
assert rebuilt.state.withdrawn == frozenset({"d3.b.txt"})
assert len(all_events) == 29
```
