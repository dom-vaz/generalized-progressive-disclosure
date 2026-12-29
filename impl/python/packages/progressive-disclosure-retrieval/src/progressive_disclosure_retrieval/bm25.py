"""Okapi BM25 over whole documents. Plain ranking over text: it knows nothing of the manifest."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping

_TOKEN = re.compile(r"\w+")


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


class BM25:
    """Okapi BM25 over whole documents. Ties break by document name, so a search is
    deterministic for a given corpus and query."""

    def __init__(self, docs: Mapping[str, str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf = {name: Counter(_tokens(text)) for name, text in docs.items()}
        self.len = {name: sum(c.values()) for name, c in self.tf.items()}
        self.avg = sum(self.len.values()) / max(len(self.len), 1)
        df: Counter[str] = Counter()
        for c in self.tf.values():
            df.update(c.keys())
        n = len(self.tf)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def rank(self, query: str) -> list[tuple[str, float]]:
        terms = _tokens(query)
        scores: list[tuple[str, float]] = []
        for name, tf in self.tf.items():
            s = 0.0
            for t in terms:
                if t in tf:
                    f = tf[t]
                    norm = self.k1 * (1 - self.b + self.b * self.len[name] / self.avg)
                    s += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            if s > 0:
                scores.append((name, s))
        return sorted(scores, key=lambda x: (-x[1], x[0]))
