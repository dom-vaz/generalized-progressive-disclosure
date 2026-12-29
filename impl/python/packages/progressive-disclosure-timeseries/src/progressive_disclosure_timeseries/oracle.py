"""The oracle of obligation O-2 for aggregates, for the conformance templates and for tests."""

from __future__ import annotations

from typing import Any


def contradicts(coarse: Any, fine: Any) -> bool:
    """The oracle of obligation O-2 for aggregates: a finer aggregate contradicts a coarser
    one if its interval leaves the coarser interval, or its range leaves the coarser range."""
    return bool(
        fine["start"] < coarse["start"]
        or fine["end"] > coarse["end"]
        or fine["min"] < coarse["min"]
        or fine["max"] > coarse["max"]
    )
