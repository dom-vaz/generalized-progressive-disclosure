"""A host, not a plug-in: it infers each demand from a viewport, and owns the policy to evict.

The manifest assigns withdrawal demands to the host (M3.19, M4.2), so this code sits outside
the plug-in seams.
"""

from __future__ import annotations

from dataclasses import dataclass

from progressive_disclosure import DemandRejected, Disclose, Episode, UnitId, Withdraw

from ._buckets import bucket_id, bucket_span
from .provider import SeriesProvider


@dataclass
class Row:
    """One aggregate that the host draws: the finest disclosed bucket for an interval."""

    start: int
    end: int
    min: float
    max: float
    mean: float


class ZoomHost:
    """A host that pushes: it infers demands from a viewport.

    `show(t0, t1)` discloses the buckets that the viewport needs, up to the resolution of
    `pixels` rows, and withdraws detail outside the viewport when the wall needs room. The
    person who looks at the chart never names a unit.
    """

    def __init__(self, episode: Episode, provider: SeriesProvider, pixels: int) -> None:
        self.ep = episode
        self.provider = provider
        self.pixels = pixels

    def show(self, t0: int, t1: int) -> list[Row]:
        target = self._target_size(t0, t1)
        while True:
            wanted = self._wanted(t0, t1, target)
            if not wanted:
                break
            if self._disclose(wanted):
                continue
            if self._evict_outside(t0, t1):
                continue
            fit = self._fit(wanted)
            if not fit or not self._disclose(fit):
                break
        return self._rows(t0, t1)

    # --- the inference
    def _target_size(self, t0: int, t1: int) -> int:
        """The finest bucket size that gives at most `pixels` rows over the viewport."""
        target = self.provider.sizes[0]
        for size in self.provider.sizes:
            if (t1 - t0) / size <= self.pixels:
                target = size
        return target

    def _wanted(self, t0: int, t1: int, target: int) -> list[UnitId]:
        out = []
        for u in self.ep.frontier().available:
            size, s, e = bucket_span(u.id)
            if s < t1 and e > t0 and size >= target:
                out.append(u.id)
        return sorted(out, key=lambda x: bucket_span(x)[1])

    def _disclose(self, ids: list[UnitId]) -> bool:
        events = self.ep.apply(Disclose(tuple(ids)))
        return not any(isinstance(e, DemandRejected) for e in events)

    def _evict_outside(self, t0: int, t1: int) -> bool:
        """Withdraw the finest detail that is wholly outside the viewport."""
        root = bucket_id(self.provider.sizes[0], 0)
        far = [
            u
            for u in self.ep.state.disclosed
            if u != root and (bucket_span(u)[2] <= t0 or bucket_span(u)[1] >= t1)
        ]
        if not far:
            return False
        finest = min(bucket_span(u)[0] for u in far)
        self.ep.apply(Withdraw(tuple(u for u in far if bucket_span(u)[0] == finest)))
        return True

    def _fit(self, ids: list[UnitId]) -> list[UnitId]:
        headroom = self.ep.frontier().budgets["rows"].headroom
        return ids[: int(headroom)]

    # --- what the host draws
    def _rows(self, t0: int, t1: int) -> list[Row]:
        disclosed = set(self.ep.state.disclosed)
        rows = []
        for u in disclosed:
            _, s, e = bucket_span(u)
            if e <= t0 or s >= t1:
                continue
            seen = [
                k
                for k in self.provider.all_covers(u)
                if bucket_span(k)[1] < t1 and bucket_span(k)[2] > t0
            ]
            if seen and all(k in disclosed for k in seen):
                continue  # in the viewport, a finer level replaces this one on the screen
            a = self.provider.payload(u)
            assert isinstance(a, dict)
            rows.append(Row(a["start"], a["end"], a["min"], a["max"], a["mean"]))
        return sorted(rows, key=lambda r: r.start)
