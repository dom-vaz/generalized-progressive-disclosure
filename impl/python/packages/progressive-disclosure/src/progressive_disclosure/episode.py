"""The two surfaces of an Episode: synchronous and asynchronous. Both drive the same state
machine in `core.py`; they differ only in how they call a plug-in."""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping, Sequence
from typing import Self

from .core import (
    Engine,
    ExtendRequest,
    Frontier,
    OpenRefused,
    PluginFailed,
    Reply,
    Request,
    State,
)
from .demands import (
    Demand,
    DemandAccepted,
    DemandRejected,
    EpisodeOpened,
    Event,
    MaterialExtended,
    Search,
    Status,
    UnitDisclosed,
)
from .model import Material, Unit, UnitId
from .plugins import (
    AsyncMaterialProvider,
    AsyncSelector,
    Extension,
    MaterialProvider,
    NoExtension,
    SearchResult,
    Selector,
)

__all__ = ["AsyncEpisode", "Episode", "OpenRefused", "ReplayMismatch"]


class _Base:
    _engine: Engine

    @property
    def state(self) -> State:
        """The disclosure State (M3.21)."""
        return self._engine.state()

    @property
    def status(self) -> Status:
        return self._engine.status

    @property
    def demands(self) -> tuple[Demand, ...]:
        """The ordered accepted demands so far (M3.26)."""
        return tuple(self._engine.demands)

    @property
    def events(self) -> tuple[Event, ...]:
        """The Event Log so far (M5.4)."""
        return tuple(self._engine.log)

    def frontier(self) -> Frontier:
        """What is available now (M4.25). It reads and changes nothing."""
        return self._engine.frontier()

    def unit(self, id: UnitId) -> Unit:
        """A unit of this Episode's Material, with its current `covers`."""
        return self._engine.unit(id)

    def refines(self, u: UnitId, v: UnitId) -> bool:
        """True when unit `u` refines unit `v` in this Episode's current Material."""
        return self._engine.refines(u, v)


class Episode(_Base):
    """An Episode with a synchronous surface.

    >>> ep = Episode.open(material, {"tokens": 400}, provider=my_provider)
    >>> ep.frontier().available
    >>> events = ep.apply(Disclose(("d1",)))
    """

    def __init__(
        self, engine: Engine, provider: MaterialProvider, selector: Selector | None
    ) -> None:
        self._engine = engine
        self._provider = provider
        self._selector = selector

    @classmethod
    def open(
        cls,
        material: Material,
        limits: Mapping[str, float],
        *,
        provider: MaterialProvider | None = None,
        selector: Selector | None = None,
    ) -> Self:
        """Open an Episode (M4.3-M4.7). Raise `OpenRefused` if no Episode can start."""
        ep = cls(Engine(selector is not None), provider or NoExtension(), selector)
        ep._drive(ep._engine.open(material, limits))
        return ep

    def apply(self, demand: Demand) -> list[Event]:
        """Apply one Demand (M4.8). Return its events; a rejection is one `DemandRejected`."""
        return self._drive(self._engine.apply(demand))

    def _drive[T](self, step: Generator[Request, Reply, T]) -> T:
        try:
            request = next(step)
            while True:
                request = step.send(self._call(request))
        except StopIteration as done:
            return done.value  # type: ignore[no-any-return]

    def _call(self, request: Request) -> Reply:
        try:
            if isinstance(request, ExtendRequest):
                return self._provider.extend(request.unit)
            assert self._selector is not None
            return self._selector.search(request.target, request.query, request.count)
        except Exception as e:  # a plug-in that raises has failed (M4.14, M4.20)
            return PluginFailed(e)

    @classmethod
    def replay(
        cls, material: Material, limits: Mapping[str, float], events: Sequence[Event]
    ) -> Self:
        """Rebuild an Episode from its first Material, its limits, and its Event Log (M5.3).
        The recorded extensions and search hits stand in for the plug-ins; rejected demands
        (`DemandRejected`) are skipped and do not reappear in the rebuilt Episode's `events`.
        Raise `ReplayMismatch` if the log does not follow from the inputs."""
        rp = _ReplayPlugins(events)
        ep = cls(Engine(rp.has_search), rp, rp)
        rp.lookup = ep.unit
        ep._drive(ep._engine.open(material, limits))
        rp.check(ep.events, rp.open_segment)
        for i, demand in enumerate(rp.demands):
            rp.prepare(i)
            rp.check(ep.apply(demand), rp.segments[i])
        return ep


class AsyncEpisode(_Base):
    """An Episode with an asynchronous surface. The state machine is the same as `Episode`'s;
    only the calls to plug-ins are awaited."""

    def __init__(
        self, engine: Engine, provider: AsyncMaterialProvider, selector: AsyncSelector | None
    ) -> None:
        self._engine = engine
        self._provider = provider
        self._selector = selector

    @classmethod
    async def open(
        cls,
        material: Material,
        limits: Mapping[str, float],
        *,
        provider: AsyncMaterialProvider | None = None,
        selector: AsyncSelector | None = None,
    ) -> Self:
        ep = cls(Engine(selector is not None), provider or _AsyncNoExtension(), selector)
        await ep._drive(ep._engine.open(material, limits))
        return ep

    async def apply(self, demand: Demand) -> list[Event]:
        return await self._drive(self._engine.apply(demand))

    @classmethod
    async def replay(
        cls, material: Material, limits: Mapping[str, float], events: Sequence[Event]
    ) -> Self:
        """Rebuild an AsyncEpisode from its first Material, its limits, and its Event Log (M5.3).
        Rejected demands (`DemandRejected`) are skipped and do not reappear in `events`."""
        rp = _AsyncReplayPlugins(events)
        ep = cls(Engine(rp.has_search), rp, rp)
        rp.lookup = ep.unit
        await ep._drive(ep._engine.open(material, limits))
        rp.check(ep.events, rp.open_segment)
        for i, demand in enumerate(rp.demands):
            rp.prepare(i)
            rp.check(await ep.apply(demand), rp.segments[i])
        return ep

    async def _drive[T](self, step: Generator[Request, Reply, T]) -> T:
        try:
            request = next(step)
            while True:
                request = step.send(await self._call(request))
        except StopIteration as done:
            return done.value  # type: ignore[no-any-return]

    async def _call(self, request: Request) -> Reply:
        try:
            if isinstance(request, ExtendRequest):
                return await self._provider.extend(request.unit)
            assert self._selector is not None
            return await self._selector.search(request.target, request.query, request.count)
        except Exception as e:
            return PluginFailed(e)


class _AsyncNoExtension:
    async def extend(self, unit: Unit) -> Extension:
        return NoExtension().extend(unit)


# --------------------------------------------------------------------------- replay


class ReplayMismatch(Exception):
    """The Event Log does not follow from the first Material and the limits."""


class _ReplayPlugins:
    """Plug-ins that give back what an Event Log recorded. The log is cut into the segment of
    `open` and one segment for each accepted demand; rejected demands changed nothing."""

    def __init__(self, events: Sequence[Event]) -> None:
        flat = [e for e in events if not isinstance(e, DemandRejected)]
        opened = next(i for i, e in enumerate(flat) if isinstance(e, EpisodeOpened))
        end = next(
            (
                i
                for i in range(opened + 1, len(flat))
                if isinstance(flat[i], MaterialExtended | DemandAccepted)
            ),
            len(flat),
        )
        self.open_segment = flat[:end]
        self.segments: list[list[Event]] = []
        accepted = False
        for e in flat[end:]:
            if isinstance(e, MaterialExtended | DemandAccepted) and accepted:
                self.segments.append([])
                accepted = False
            if not self.segments:
                self.segments.append([])
            self.segments[-1].append(e)
            accepted = accepted or isinstance(e, DemandAccepted)
        self.demands = [
            next(e.demand for e in s if isinstance(e, DemandAccepted)) for s in self.segments
        ]
        self.has_search = any(isinstance(d, Search) for d in self.demands)
        self.lookup: Callable[[UnitId], Unit]
        self._ext = [e for e in self.open_segment if isinstance(e, MaterialExtended)]
        self._search: SearchResult | None = None

    def prepare(self, i: int) -> None:
        """Load the recorded replies of the i-th accepted demand."""
        seg, demand = self.segments[i], self.demands[i]
        exts = [e for e in seg if isinstance(e, MaterialExtended)]
        if isinstance(demand, Search):
            hits, exts = exts[0], exts[1:]
            new = {u.id: u for u in hits.units}
            shown = [e.unit for e in seg if isinstance(e, UnitDisclosed)]
            order = shown + [u for u in new if u not in shown]
            self._search = SearchResult(
                tuple(new[u] if u in new else self.lookup(u) for u in order), hits.edges
            )
        self._ext = exts

    @staticmethod
    def check(rebuilt: Sequence[Event], recorded: Sequence[Event]) -> None:
        if list(rebuilt) != list(recorded):
            raise ReplayMismatch(
                f"the log does not follow: recorded {recorded!r}, rebuilt {rebuilt!r}"
            )

    def extend(self, unit: Unit) -> Extension:
        if not self._ext:
            raise ReplayMismatch(f"no recorded extension for {unit.id}")
        e = self._ext.pop(0)
        return Extension(e.units, e.edges)

    def search(self, target: Unit, query: object, count: int) -> SearchResult:
        if self._search is None:
            raise ReplayMismatch("no recorded search")
        result, self._search = self._search, None
        return result


class _AsyncReplayPlugins(_ReplayPlugins):
    async def extend(self, unit: Unit) -> Extension:  # type: ignore[override]
        return _ReplayPlugins.extend(self, unit)

    async def search(  # type: ignore[override]
        self, target: Unit, query: object, count: int
    ) -> SearchResult:
        return _ReplayPlugins.search(self, target, query, count)
