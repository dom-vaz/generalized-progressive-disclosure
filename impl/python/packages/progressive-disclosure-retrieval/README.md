# progressive-disclosure-retrieval

Progressive disclosure retrieval over a corpus of Markdown documents for [`progressive-disclosure`](../progressive-disclosure/). The corpus is modeled as a single zero-cost search target (`covers="unbounded"`); an Okapi BM25 `Selector` surfaces candidate documents into the Frontier at zero budget cost, and the host discloses only what it needs.

> **Install from Git (until published to PyPI):** add `progressive-disclosure` and `progressive-disclosure-markdown` from Git first, then `progressive-disclosure-retrieval` — see [`docs/quickstart.md`](../../../../docs/quickstart.md).

```python
from progressive_disclosure import Disclose, Episode, Search
from progressive_disclosure_retrieval import Corpus

corpus = Corpus(
    {
        "refunds": "# Refund policy\n\nMoney back within 14 days for digital goods.\n",
        "shipping": "# Shipping\n\nDelivery takes three to ten days.\n",
    }
)

ep = Episode.open(corpus.build(), {"words": 400}, provider=corpus, selector=corpus)
ep.apply(Search("corpus", "refund digital goods", count=3))  # 0 words spent
ep.apply(Disclose(("refunds:doc",)))  # spend budget only on the chosen document
assert "refunds:doc" in ep.state.disclosed
```

Uses only the Python standard library; budgets are measured in `words` (`wall`).
