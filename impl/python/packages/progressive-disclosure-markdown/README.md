# progressive-disclosure-markdown

Markdown document navigation plugin for [`progressive-disclosure`](../progressive-disclosure/). Parses a Markdown document once and expands it lazily one heading level at a time (`document → h1 → h2 → … → text`).

> **Install from Git (until published to PyPI):** add `progressive-disclosure` from Git first, then `progressive-disclosure-markdown` — see [`docs/quickstart.md`](../../../../docs/quickstart.md).

```python
from progressive_disclosure import Disclose, Episode
from progressive_disclosure_markdown import MarkdownProvider, sample_document

provider = MarkdownProvider(sample_document(), name="Refund policy")
episode = Episode.open(provider.build(), {"words": 60}, provider=provider)

for unit in episode.frontier().available:
    print(unit.id, unit.scent, unit.cost["words"].estimate)

episode.apply(Disclose(("refund-policy",)))
print(provider.payload("refund-policy"))
```

A section's coarse view is its heading plus its opening paragraph copied verbatim from its own text — requiring no LLM summarizer or external tokenizer while keeping true coarsening (Obligation O-2) intact. The declared budget is `words` (`gradient`).
