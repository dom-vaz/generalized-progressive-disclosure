"""Demands (M3.19) and events (manifest Section 5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from .model import Unit, UnitId

# --------------------------------------------------------------------------- demands


@dataclass(frozen=True, slots=True)
class Disclose:
    """Add the named units to `disclosed` (M4.12-M4.15)."""

    units: tuple[UnitId, ...]


@dataclass(frozen=True, slots=True)
class Withdraw:
    """Move the named units, and the units that lose their last chain to a root, to
    `withdrawn` (M4.16-M4.18)."""

    units: tuple[UnitId, ...]


@dataclass(frozen=True, slots=True)
class Search:
    """Ask the Selector for up to `count` covers of `target` that match `query` (M4.19-M4.23).
    `query` is opaque to the core."""

    target: UnitId
    query: object
    count: int
    disclose: bool = False


@dataclass(frozen=True, slots=True)
class Close:
    """End the episode with status `satisfied` (M4.24)."""


type Demand = Disclose | Withdraw | Search | Close


# --------------------------------------------------------------------------- events

type Status = Literal["open", "satisfied", "exhausted", "complete"]

type Reason = Literal[
    "not-open",
    "unknown-unit",
    "not-available",
    "wall",
    "extension-failed",
    "extension-invalid",
    "not-disclosed",
    "root",
    "not-a-search-target",
    "search-failed",
    "too-many-hits",
    "search-invalid",
    "no-selector",
]


@dataclass(frozen=True, slots=True)
class EpisodeOpened:
    roots: tuple[UnitId, ...]
    spent: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class DemandAccepted:
    demand: Demand


@dataclass(frozen=True, slots=True)
class DemandRejected:
    demand: Demand
    reason: Reason


@dataclass(frozen=True, slots=True)
class UnitDisclosed:
    unit: UnitId
    spent: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class UnitWithdrawn:
    unit: UnitId
    spent: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class MaterialExtended:
    units: tuple[Unit, ...]
    edges: tuple[tuple[UnitId, UnitId], ...]


@dataclass(frozen=True, slots=True)
class LimitCrossed:
    budget: str
    spent: float


@dataclass(frozen=True, slots=True)
class EpisodeStopped:
    status: Literal["satisfied", "exhausted", "complete"]


type Event = (
    EpisodeOpened
    | DemandAccepted
    | DemandRejected
    | UnitDisclosed
    | UnitWithdrawn
    | MaterialExtended
    | LimitCrossed
    | EpisodeStopped
)
