"""The seams (manifest Section 6) as protocols, in a synchronous and an asynchronous form, and the
structural defaults that M6.8 requires.

A plug-in that raises an exception has failed (M4.14, M4.20). The core turns the failure into
a rejection of the demand and changes nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from .model import Unit, UnitId

if TYPE_CHECKING:
    from .episode import AsyncEpisode, Episode


@dataclass(frozen=True, slots=True)
class Extension:
    """The reply of `extend`: new units and new edges (finer id, coarser id) (M6.10)."""

    units: Sequence[Unit] = ()
    edges: Sequence[tuple[UnitId, UnitId]] = ()


@dataclass(frozen=True, slots=True)
class SearchResult:
    """The reply of `search`: hits in the Selector's order, and their edges (M6.11)."""

    hits: Sequence[Unit] = ()
    edges: Sequence[tuple[UnitId, UnitId]] = field(default=())


class MaterialProvider(Protocol):
    """Supplies the covers of a unit with `covers = pending` (M6.10). How a host obtains the
    first Material from a provider is not specified by the manifest (M6.9)."""

    def extend(self, unit: Unit) -> Extension: ...


class AsyncMaterialProvider(Protocol):
    async def extend(self, unit: Unit) -> Extension: ...


class Selector(Protocol):
    """Answers a `search` demand (M6.11). Relevance is its own business (M6.12)."""

    def search(self, target: Unit, query: object, count: int) -> SearchResult: ...


class AsyncSelector(Protocol):
    async def search(self, target: Unit, query: object, count: int) -> SearchResult: ...


class PayloadSource(Protocol):
    """Returns the payload of a unit. Called by the host, never by the core (M6.13)."""

    def payload(self, unit: UnitId) -> object: ...


# --------------------------------------------------------------------------- defaults (M6.8)


class NoExtension:
    """The default Material Provider for a complete Material given as data. A complete
    Material has no unit with `covers = pending`, so the core never calls `extend`."""

    def extend(self, unit: Unit) -> Extension:
        raise LookupError(
            f"no provider: unit {unit.id} is pending, but the Material was given as data"
        )


class InMemoryPayloadSource:
    """The default Payload Source: returns the payload stored on the unit (Unit.payload)."""

    def __init__(self, episode: Episode | AsyncEpisode) -> None:
        self._episode = episode

    def payload(self, unit: UnitId) -> object:
        return self._episode.unit(unit).payload
