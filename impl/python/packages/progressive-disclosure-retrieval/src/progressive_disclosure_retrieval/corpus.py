"""The corpus: a Material Provider, a Selector, and a Payload Source for many documents."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    Extension,
    Material,
    SearchResult,
    Strata,
    Unit,
    UnitId,
)
from progressive_disclosure_markdown import MarkdownProvider

from .bm25 import BM25

MANIFEST_MAJOR = 1
STRATA = Strata.chain("corpus", "document", "h1", "h2", "h3", "h4", "h5", "h6", "text")
BUDGET = BudgetDeclaration("words", "words", "wall")
ROOT = "corpus"


class Corpus:
    """A Material Provider, a Selector, and a Payload Source for a corpus of documents.

    Construct it once; parsing and indexing happen here, not in `open` (manifest Annex A.2).
    """

    manifest_major = MANIFEST_MAJOR

    def __init__(self, documents: Mapping[str, str]) -> None:
        self.docs = {
            name: MarkdownProvider(text, name=name, namespace=name)
            for name, text in documents.items()
        }
        self.index = BM25(documents)

    def build(self) -> Material:
        root = Unit(
            ROOT,
            "corpus",
            f"{len(self.docs)} documents. Search to see candidates.",
            {"words": Cost(0)},
            "unbounded",
        )
        return Material(STRATA, (BUDGET,), (root,))

    def search(self, target: Unit, query: object, count: int) -> SearchResult:
        """The Selector (M6.11): the `count` best documents for the query, best first.

        The Frontier is a set (M3.30), so the order of the hits does not reach the consumer.
        The rank and the score go into the scent of each hit instead: scent is how a plug-in
        tells the consumer about a unit before disclosure (C3). A hit that is already in the
        Material keeps the scent of its first search, because a unit never changes (M3.13).
        """
        ranked = self.index.rank(str(query))
        hits = tuple(
            replace(
                root := self._doc_root(name),
                scent=f"{root.scent} (rank {i} of {len(ranked)}, score {score:.2f})",
            )
            for i, (name, score) in enumerate(ranked[:count], 1)
        )
        return SearchResult(hits, tuple((h.id, ROOT) for h in hits))

    def extend(self, unit: Unit) -> Extension:
        """The Material Provider (M6.10): the sections of a document, or of a section."""
        return self._provider(unit.id).extend(unit)

    def payload(self, unit: UnitId) -> object:
        return self._provider(unit).payload(unit)

    def _doc_root(self, name: str) -> Unit:
        return self.docs[name].build().units[0]

    def _provider(self, unit: UnitId) -> MarkdownProvider:
        return self.docs[unit.split(":", 1)[0]]
