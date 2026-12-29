# progressive-disclosure

Python reference implementation of the [Generalized Progressive Disclosure manifest](../../../../spec/manifest.md). Zero runtime dependencies; requires Python 3.12+.

```python
from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    Disclose,
    Episode,
    Material,
    Strata,
    Unit,
)

material = Material(
    strata=Strata.chain("title", "section"),
    budgets=(BudgetDeclaration("tokens", "tokens", "wall"),),
    units=(
        Unit("doc", "title", "A document", {"tokens": Cost(10)}),
        Unit("s1", "section", "Section one", {"tokens": Cost(40)}),
    ),
    edges=(("s1", "doc"),),
)

episode = Episode.open(material, {"tokens": 100})
assert [u.id for u in episode.frontier().available] == ["s1"]
events = episode.apply(Disclose(("s1",)))
assert episode.frontier().budgets["tokens"].spent == 50
```

`AsyncEpisode` exposes the exact same surface with `async`/`await` (including `AsyncEpisode.replay`). Both surfaces drive a single Sans-I/O state machine so sync and async behavior can never drift.

For ready-to-use domain plugins, see:
- [`progressive-disclosure-markdown`](../progressive-disclosure-markdown/) — document navigation
- [`progressive-disclosure-retrieval`](../progressive-disclosure-retrieval/) — BM25 corpus search
- [`progressive-disclosure-timeseries`](../progressive-disclosure-timeseries/) — push-driven numeric level of detail
