"""The Material Provider and Payload Source for one numeric series."""

from __future__ import annotations

from collections.abc import Sequence

from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    Extension,
    Material,
    Strata,
    Unit,
    UnitId,
)

from ._buckets import bucket_id, bucket_span

MANIFEST_MAJOR = 1
BUDGET = BudgetDeclaration("rows", "rows", "wall")


class SeriesProvider:
    """A Material Provider and a Payload Source for one series.

    `sizes` are the bucket sizes, coarsest first; each must divide the one before it, and the
    first must be the length of the series. Every bucket costs one row: one aggregate that
    the host fetches and holds.
    """

    manifest_major = MANIFEST_MAJOR

    def __init__(self, values: Sequence[float], sizes: Sequence[int]) -> None:
        if not sizes or sizes[0] != len(values):
            raise ValueError("the first size must be the length of the series")
        if any(sizes[i] % sizes[i + 1] for i in range(len(sizes) - 1)):
            raise ValueError("each size must divide the size before it")
        self.values = list(values)
        self.sizes = list(sizes)
        self.strata = Strata.chain(*(f"size-{s}" for s in sizes))

    def build(self) -> Material:
        return Material(self.strata, (BUDGET,), (self._unit(self.sizes[0], 0),))

    def extend(self, unit: Unit) -> Extension:
        kids = [self._unit(size, s) for size, s in self._children(unit.id)]
        return Extension(tuple(kids), tuple((k.id, unit.id) for k in kids))

    def payload(self, unit: UnitId) -> object:
        return self._aggregate(*bucket_span(unit)[1:])

    def all_covers(self, unit: UnitId) -> list[UnitId]:
        return [bucket_id(size, s) for size, s in self._children(unit)]

    def _children(self, unit: UnitId) -> list[tuple[int, int]]:
        size, start, end = bucket_span(unit)
        i = self.sizes.index(size)
        if i + 1 == len(self.sizes):
            return []
        finer = self.sizes[i + 1]
        return [(finer, s) for s in range(start, end, finer)]

    def _aggregate(self, start: int, end: int) -> dict[str, float]:
        xs = self.values[start:end]
        return {
            "start": start,
            "end": end,
            "min": min(xs),
            "max": max(xs),
            "mean": sum(xs) / len(xs),
            "n": len(xs),
        }

    def _unit(self, size: int, start: int) -> Unit:
        agg = self._aggregate(start, start + size)
        leaf = size == self.sizes[-1]
        scent = {"start": start, "end": start + size, "min": agg["min"], "max": agg["max"]}
        return Unit(
            bucket_id(size, start),
            f"size-{size}",
            scent,
            {"rows": Cost(1)},
            "complete" if leaf else "pending",
            agg,
        )
