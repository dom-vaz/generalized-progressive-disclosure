"""Progressive disclosure retrieval over a corpus of Markdown documents.

The corpus is too large to list, so the first Material has one unit: a root with cost zero
and `covers = unbounded`, a search target (manifest M3.10, M4.19). A `search` demand asks the
BM25 Selector for up to `count` documents; each hit is a document root, which the Material
Provider then extends into sections and texts, one level at a time.

    corpus  ->  search hits (documents)  ->  sections  ->  full text

The budget is `words`, a wall: the space left in a model's context. Words, not tokens,
because the package uses no tokenizer; a host with a tokenizer supplies its own costs.
"""

from .bm25 import BM25
from .corpus import BUDGET, MANIFEST_MAJOR, ROOT, STRATA, Corpus

__all__ = ["BM25", "BUDGET", "MANIFEST_MAJOR", "ROOT", "STRATA", "Corpus"]
__version__ = "1.0.0rc1"
