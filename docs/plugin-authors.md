# Writing a Plugin

This guide is for **plugin authors** connecting their own data source, document store, tool catalog, or telemetry stream to Generalized Progressive Disclosure.

The core never reads your content. Your plugin tells the engine what units exist, how they refine one another, what each unit costs, and what short `scent` describes it. The core handles graph validation, Frontier generation, budget accounting, atomic rejections, cascading withdrawals, and deterministic replay.

Every Python block below runs in order and is executed in CI.

---

## 1. The three seams

A domain implements only the seams it needs:

```mermaid
flowchart TB
    Host["Host Application"]
    Core["GPD Core (pure, no I/O)"]
    MP["Material Provider<br/>build() · extend(unit)"]
    SE["Selector<br/>search(target, query, count)"]
    PS["Payload Source<br/>payload(unit_id)"]

    Host -- "Demand" --> Core
    Core -- "extend() on pending unit" --> MP
    Core -- "search() on unbounded unit" --> SE
    Host -- "payload() for disclosed unit" --> PS
```

| Seam | What you provide | When the core calls it |
|---|---|---|
| **Material Provider** | Initial `Material` (roots) and later covers of lazy units | `extend(unit)` right before disclosing a unit with `covers="pending"` |
| **Selector** | Candidate hits matching an opaque query under an `unbounded` target | `search(target, query, count)` on a `Search` demand |
| **Payload Source** | Actual content for a unit ID | **Never.** The host calls it when rendering or feeding a disclosed unit |

If `extend` or `search` raises an exception, the core treats it as a plugin failure, rejects the demand atomically (`extension-failed` or `search-failed`), and leaves the episode unchanged ([M4.10](../spec/manifest.md)).

---

## 2. Building a Material Provider step by step

Suppose our domain is a structured user guide with topics and steps inside each topic:

```python
from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    Extension,
    Material,
    Strata,
    Unit,
)

OUTLINE = {
    "Setup": {
        "Install": "Run the installer. It asks for a folder and creates a shortcut.",
        "Configure": "Open settings. Choose a language and a theme.",
    },
    "Use": {
        "Open a file": "Press Ctrl+O and choose a file.",
        "Save": "Press Ctrl+S. The first save asks for a name.",
    },
}
```

First, declare the **strata** (coarse to fine) and the **budget** (here, word count as a soft `gradient`):

```python
STRATA = Strata.chain("outline", "topic", "step")
BUDGET = BudgetDeclaration("words", "words", "gradient")


def words(text: str) -> int:
    return len(text.split())
```

Next, write the provider. Each `Unit` needs:
- a unique `id` within the Material;
- a single `stratum`;
- a `scent` (shown in the Frontier before the consumer spends budget);
- a `cost` entry for every declared budget;
- `covers`: `"pending"` if finer units exist and will be returned by `extend()`, `"complete"` if it is a leaf (or its covers are already included), or `"unbounded"` if covers arrive only via `Search`.

```python
class OutlineProvider:
    def __init__(self, outline: dict[str, dict[str, str]]) -> None:
        self.outline = outline

    def build(self) -> Material:
        """Initial Material: just the root. Topics load lazily on open."""
        text = "Topics: " + ", ".join(self.outline)
        root = Unit(
            id="outline",
            stratum="outline",
            scent=f"{len(self.outline)} topics",
            cost={"words": Cost(words(text))},
            covers="pending",
            payload=text,
        )
        return Material(STRATA, (BUDGET,), (root,))

    def extend(self, unit: Unit) -> Extension:
        """Return every direct cover of `unit` (Obligation O-4)."""
        if unit.id == "outline":
            kids = [self._topic(name) for name in self.outline]
        else:
            kids = [self._step(unit.id, name) for name in self.outline[unit.id]]
        return Extension(tuple(kids), tuple((k.id, unit.id) for k in kids))

    def _topic(self, name: str) -> Unit:
        text = f"{name}: " + ", ".join(self.outline[name])
        return Unit(
            id=name,
            stratum="topic",
            scent=name,
            cost={"words": Cost(words(text))},
            covers="pending",
            payload=text,
        )

    def _step(self, topic: str, name: str) -> Unit:
        text = self.outline[topic][name]
        return Unit(
            id=f"{topic}/{name}",
            stratum="step",
            scent=name,
            cost={"words": Cost(words(text))},
            covers="complete",
            payload=text,
        )
```

Notice how each topic's payload lists its steps: it is a complete view of that topic at lower resolution (**C2**), and no individual step contradicts it (**O-2**).

---

## 3. Running your provider

```python
from progressive_disclosure import Disclose, Episode

provider = OutlineProvider(OUTLINE)
episode = Episode.open(provider.build(), {"words": 40}, provider=provider)
assert {u.id for u in episode.frontier().available} == {"Setup", "Use"}

episode.apply(Disclose(("Setup",)))
assert "Setup/Install" in {u.id for u in episode.frontier().available}
assert episode.refines("Setup/Install", "outline")
```

The core called `extend("outline")` during `open`, and `extend("Setup")` right before disclosing `"Setup"`. It never calls `extend()` on a unit with `covers="complete"`.

---

## 4. Checked rules vs. plugin obligations

The core enforces structural rules automatically. If an extension violates any of them, the demand is rejected with `extension-invalid` and nothing changes:

| Structural rule checked by the core | Manifest rule |
|---|---|
| Every `id` is unique within the Material | M3.3 |
| Every unit has a non-negative cost in every declared budget | M3.3 |
| Every edge goes from a finer stratum to a strictly coarser one | M3.7 |
| Extensions add no roots, and every new unit refines the extended unit | M3.14, M6.10 |
| Extensions never mutate existing units or add parents to existing units | M3.13, M3.14 |

Because payloads are opaque, **four rules cannot be checked by the core**. These are **Obligations** ([manifest Section 7](../spec/manifest.md#7-obligations)) — promises your plugin makes and tests with domain-specific oracles:

| # | Obligation | What you promise | Oracle signature |
|---|---|---|---|
| **O-1** | Coherence | Every reachable `State` is a usable view at its resolution | `usable(disclosed) -> bool` |
| **O-2** | True coarsening | A finer unit never contradicts a coarser unit it refines | `contradicts(coarse, fine) -> bool` |
| **O-3** | Cost honesty | Actual payload cost lies within `estimate ± tolerance` | `measure(payload, budget) -> float` |
| **O-4** | Frontier completeness | `extend(u)` returns *every* cover of `u` | `all_covers(id) -> set[UnitId]` |

---

## 5. Testing your obligations

For `OutlineProvider`, **O-3** (word-count honesty) and **O-4** (complete covers) are straightforward to verify mechanically:

```python
def walk(p: OutlineProvider):
    stack = [p.build().units[0]]
    while stack:
        unit = stack.pop()
        yield unit
        if unit.covers == "pending":
            stack.extend(p.extend(unit).units)


for unit in walk(provider):
    assert unit.cost["words"].estimate == words(str(unit.payload))  # O-3
    if unit.covers == "pending":
        covers = {k.id for k in provider.extend(unit).units}
        expected = (
            set(OUTLINE)
            if unit.id == "outline"
            else {f"{unit.id}/{s}" for s in OUTLINE[unit.id]}
        )
        assert covers == expected  # O-4
```

The shared conformance runner can also run all four obligation templates against your plugin via an adapter (`uv run tools/conformance-runner/runner.py obligations -- <adapter>`). See [`implementers.md`](implementers.md) for details.

---

## 6. Adding a Selector for unbounded material

When a parent has too many covers to enumerate up front (a document corpus, codebase, or large API catalog), mark it `covers="unbounded"`. It becomes a **search target**, and covers enter the Material only via `Search` demands handled by a `Selector`:

```python
from progressive_disclosure import Search, SearchResult

FAQ = {
    "refund": "We refund within 14 days.",
    "delivery": "Delivery takes three to ten days.",
    "password": "Use the link on the login page to reset it.",
}


class FaqSelector:
    def search(self, target: Unit, query: object, count: int) -> SearchResult:
        terms = set(str(query).lower().split())
        ranked = sorted(FAQ, key=lambda k: -len(terms & set(FAQ[k].lower().split())))
        hits = tuple(
            Unit(
                id=k,
                stratum="answer",
                scent=f"{k} (rank {i})",
                cost={"words": Cost(words(FAQ[k]))},
                covers="complete",
                payload=FAQ[k],
            )
            for i, k in enumerate(ranked[:count], 1)
        )
        return SearchResult(hits, tuple((h.id, target.id) for h in hits))


faq_root = Unit(
    id="faq",
    stratum="all",
    scent=f"{len(FAQ)} answers. Search to see candidates.",
    cost={"words": Cost(0)},
    covers="unbounded",
)
faq = Material(Strata.chain("all", "answer"), (BUDGET,), (faq_root,))
ep = Episode.open(faq, {"words": 20}, selector=FaqSelector())
ep.apply(Search("faq", "how long is delivery", count=1))
assert [u.id for u in ep.frontier().available] == ["delivery"]
```

Three practical notes on `Selector` plugins:
- **Search spends zero budget.** Hits land in the Frontier so the consumer can inspect costs first (or pass `Search(..., disclose=True)` to search and disclose atomically).
- **The Frontier is a set.** Hit order does not survive into the Frontier ([M3.30](../spec/manifest.md)). Put ranking metadata (rank, score) into each hit's `scent`, just like `FaqSelector` does.
- **Relevance is your domain's responsibility.** The manifest deliberately makes no rule about search quality ([M6.12](../spec/manifest.md)); scent protects the consumer before anything is spent.

---

## 7. Asynchronous plugins

If your storage, index, or API is asynchronous, implement `async def extend(...)` and `async def search(...)` and drive the episode with `AsyncEpisode`. The core state machine is identical; only plugin calls are awaited.

---

## 8. Keep content out of the core

The engine works across documents, retrieval, time series, and agent skills *only* because the core never inspects content. Keep tokenizers, parsers, embeddings, ranking, and summaries strictly inside your plugins. If you ever feel forced to make the core understand your content, treat that as a design smell — or a specification defect worth reporting.
