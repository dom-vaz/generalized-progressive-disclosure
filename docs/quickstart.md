# Quickstart (Python)

This guide walks through the Python reference implementation (`progressive-disclosure`) and its domain plugins. You need **Python 3.12+** and [`uv`](https://docs.astral.sh/uv/).

Until the packages are published to PyPI, install the core package first and then any domain plugins you need directly from this repository (add them in this order so `uv` resolves inter-package dependencies from Git rather than PyPI):

```bash
# 1. Core engine (zero dependencies)
uv add "progressive-disclosure @ git+https://github.com/dom-vaz/generalized-progressive-disclosure#subdirectory=impl/python/packages/progressive-disclosure"

# 2. Optional domain plugins used in this guide
uv add "progressive-disclosure-markdown @ git+https://github.com/dom-vaz/generalized-progressive-disclosure#subdirectory=impl/python/packages/progressive-disclosure-markdown"
uv add "progressive-disclosure-retrieval @ git+https://github.com/dom-vaz/generalized-progressive-disclosure#subdirectory=impl/python/packages/progressive-disclosure-retrieval"
uv add "progressive-disclosure-timeseries @ git+https://github.com/dom-vaz/generalized-progressive-disclosure#subdirectory=impl/python/packages/progressive-disclosure-timeseries"
```

All Python blocks below run sequentially in one session and are executed in CI.

---

## 1. Core vocabulary

| Term | Meaning |
|---|---|
| **Unit** | One addressable piece of material (a document, section, skill, or aggregate). |
| **Frontier** | Read-only view of what you can ask for next, with each unit's `scent` and `cost`, plus budget headroom. |
| **Demand** | An explicit request: `Disclose`, `Withdraw`, `Search`, or `Close`. |
| **Budget** | What disclosure spends, with a `limit` and a `form` (`wall` or `gradient`). |

---

## 2. Navigate a document one layer at a time

`MarkdownProvider` parses a Markdown document into strata (`document → h1 → h2 → … → text`) using a `gradient` budget in words. Only the root opens at first; deeper levels load lazily when demanded.

```python
from progressive_disclosure import Disclose, Episode, LimitCrossed
from progressive_disclosure_markdown import MarkdownProvider, sample_document

provider = MarkdownProvider(sample_document(), name="Refund policy")
episode = Episode.open(provider.build(), {"words": 30}, provider=provider)

# Inspect the Frontier before spending anything
print([u.id for u in episode.frontier().available])  # ['refund-policy']

# Disclose one level deeper -> the provider lazily supplies the three sections
episode.apply(Disclose(("refund-policy",)))
sections = {u.id: u.cost["words"].estimate for u in episode.frontier().available}
print(sections)

# Disclose one section: its payload is its heading + opening paragraph
events = episode.apply(Disclose(("refund-policy/digital-goods",)))
print(provider.payload("refund-policy/digital-goods"))
assert any(isinstance(e, LimitCrossed) for e in events)  # gradient crossed the 30-word target
```

Because the Markdown budget is a **gradient**, crossing 30 words is allowed — the engine records a `LimitCrossed` event so the host can observe the overage and decide whether to stop or trim.

---

## 3. Hard walls, atomic rejection, and explicit withdrawal

A **wall** budget is different: any demand that would exceed the limit is rejected **atomically** (nothing changes, and the Event Log records `DemandRejected`). To make room, the host issues an explicit `Withdraw` demand — reclaiming the withdrawn unit's cost while keeping it visible in the Frontier so it can be re-requested later.

```python
from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    DemandRejected,
    Material,
    Strata,
    Unit,
    Withdraw,
)

skills = Material(
    strata=Strata.chain("index", "summary", "body"),
    budgets=(BudgetDeclaration("tokens", "tokens", "wall"),),
    units=(
        Unit("triage", "index", "Incident triage", {"tokens": Cost(10)}),
        Unit("triage/summary", "summary", "Triage overview", {"tokens": Cost(25)}),
        Unit("triage/body", "body", "Full runbook", {"tokens": Cost(80)}),
        Unit("sql", "index", "Warehouse SQL", {"tokens": Cost(10)}),
        Unit("sql/summary", "summary", "Safe SQL guide", {"tokens": Cost(30)}),
    ),
    edges=(
        ("triage/summary", "triage"),
        ("triage/body", "triage/summary"),
        ("sql/summary", "sql"),
    ),
)

wall_ep = Episode.open(skills, {"tokens": 140})
wall_ep.apply(Disclose(("triage/summary",)))
wall_ep.apply(Disclose(("triage/body",)))  # spent: 125 / 140

# Asking for sql/summary (30 tokens) would reach 155 > 140 -> rejected atomically
rejected = wall_ep.apply(Disclose(("sql/summary",)))
assert isinstance(rejected[0], DemandRejected) and rejected[0].reason == "wall"
assert wall_ep.frontier().budgets["tokens"].spent == 125

# Explicit eviction frees 80 tokens; triage/body stays tracked in `withdrawn`
wall_ep.apply(Withdraw(("triage/body",)))
assert "triage/body" in wall_ep.state.withdrawn
assert wall_ep.frontier().budgets["tokens"].spent == 45

# Now sql/summary fits comfortably
wall_ep.apply(Disclose(("sql/summary",)))
assert wall_ep.frontier().budgets["tokens"].spent == 75
```

Any rule violation produces an atomic `DemandRejected` with a normative reason code (`unknown-unit`, `not-available`, `wall`, `not-disclosed`, `root`, etc.):

```python
bad = wall_ep.apply(Disclose(("no-such-unit",)))
assert isinstance(bad[0], DemandRejected) and bad[0].reason == "unknown-unit"
```

---

## 4. Search a corpus too large to list

When the top level has hundreds or thousands of items, disclosing every root would blow the budget at `open`. Instead, the root declares `covers="unbounded"` — making it a **search target**. A `Search` demand asks a `Selector` plugin for candidate hits and puts them into the Frontier at **zero budget cost**; you pay only when you disclose a hit.

```python
from progressive_disclosure import Search
from progressive_disclosure_retrieval import Corpus

corpus = Corpus({
    "refunds": "# Refund policy\n\nMoney back within 14 days for digital goods.\n",
    "shipping": "# Shipping\n\nDelivery takes three to ten days.\n",
    "privacy": "# Privacy\n\nWe keep an order for ten years.\n",
})

search_ep = Episode.open(corpus.build(), {"words": 50}, provider=corpus, selector=corpus)
search_ep.apply(Search("corpus", "refund digital goods", count=2))

# Search spent 0 words; each hit carries its rank and score in its scent
assert search_ep.frontier().budgets["words"].spent == 0
for hit in search_ep.frontier().available:
    print(hit.id, "-", hit.scent)

# Spend budget only on the document you actually want
search_ep.apply(Disclose(("refunds:doc",)))
```

---

## 5. Non-text, push-driven disclosure (time series)

The core knows nothing about text or human clicks. `progressive-disclosure-timeseries` proves both: payloads are numeric aggregates (`min`, `max`, `mean`), and `ZoomHost` infers `Disclose` and `Withdraw` demands automatically from a chart viewport — evicting out-of-view detail whenever the row wall needs room.

```python
import math

from progressive_disclosure_timeseries import SeriesProvider, ZoomHost

values = [20 + 5 * math.sin(minute / 120) for minute in range(1440)]
series = SeriesProvider(values, sizes=[1440, 60, 10, 1])
ts_ep = Episode.open(series.build(), {"rows": 120}, provider=series)
host = ZoomHost(ts_ep, series, pixels=48)

day_view = host.show(0, 1440)  # whole day at 60-minute resolution (24 rows)
zoom_view = host.show(600, 630)  # half-hour zoom at 1-minute resolution (30 rows)
assert len(day_view) == 24 and len(zoom_view) == 30
```

---

## 6. Save an episode and replay it deterministically

Every transition is recorded as an event. Given the initial `Material`, the `limits`, and the `Event Log`, `Episode.replay` reconstructs the exact state without calling any plugins again.

```python
import json

from progressive_disclosure import codec

saved = json.dumps({
    "material": codec.material_to_json(provider.build()),
    "limits": {"words": 30},
    "events": [codec.event_to_json(e) for e in episode.events],
})

data = json.loads(saved)
rebuilt = Episode.replay(
    codec.material_from_json(data["material"]),
    data["limits"],
    [codec.event_from_json(e) for e in data["events"]],
)
assert rebuilt.state == episode.state
assert rebuilt.demands == episode.demands
```

---

## 7. The asynchronous surface

`AsyncEpisode` drives the exact same Sans-I/O state machine and awaits your plugins (`async def extend`, `async def search`). It also supports `AsyncEpisode.replay`.

```python
import asyncio

from progressive_disclosure import AsyncEpisode


class AsyncMarkdown:
    def __init__(self, inner: MarkdownProvider) -> None:
        self.inner = inner

    async def extend(self, unit):
        return self.inner.extend(unit)  # a real plugin would await I/O here


async def main() -> None:
    ep = await AsyncEpisode.open(
        provider.build(), {"words": 120}, provider=AsyncMarkdown(provider)
    )
    await ep.apply(Disclose(("refund-policy",)))
    rebuilt = await AsyncEpisode.replay(provider.build(), {"words": 120}, ep.events)
    assert rebuilt.state == ep.state


asyncio.run(main())
```

---

## Next steps

- Run the full **Agent Skill Loader** demo from the repo root:
  `uv run --project impl/python impl/python/examples/agent_skills_demo.py`
- Connect your own domain or store: [`plugin-authors.md`](plugin-authors.md)
- Implement the manifest in another language (or with a coding agent): [`implementers.md`](implementers.md)
