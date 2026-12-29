"""The core: the state machine of the manifest, with no input and no output (M1.3, M6.2).

The two operations that can need a plug-in — `open` and `apply` — are generators. They
*yield* a request (`ExtendRequest` or `SearchRequest`) and receive the plug-in's reply, or a
`PluginFailed`. A driver in `episode.py` calls the plug-ins, synchronously or asynchronously.
So one state machine serves both surfaces, and the core never waits on I/O itself.

Every check of a demand runs before the first change (M4.10). Extensions are validated in
an `_Overlay` and committed only when the whole demand passes.
"""

from __future__ import annotations

import math
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, field, replace

from .demands import (
    Close,
    Demand,
    DemandAccepted,
    DemandRejected,
    Disclose,
    EpisodeOpened,
    EpisodeStopped,
    Event,
    LimitCrossed,
    MaterialExtended,
    Reason,
    Search,
    Status,
    UnitDisclosed,
    UnitWithdrawn,
    Withdraw,
)
from .model import BudgetDeclaration, Cost, Covers, Material, Stratum, Unit, UnitId
from .plugins import Extension, SearchResult

# --------------------------------------------------------------------------- requests and results


@dataclass(frozen=True, slots=True)
class ExtendRequest:
    unit: Unit


@dataclass(frozen=True, slots=True)
class SearchRequest:
    target: Unit
    query: object
    count: int


@dataclass(frozen=True, slots=True)
class PluginFailed:
    error: BaseException


type Request = ExtendRequest | SearchRequest
type Reply = Extension | SearchResult | PluginFailed
type Step[T] = Generator[Request, Reply, T]


class OpenRefused(Exception):
    """`open` created no Episode (M4.3, M4.5)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True, slots=True)
class AvailableUnit:
    id: UnitId
    scent: object
    stratum: Stratum
    cost: Mapping[str, Cost]


@dataclass(frozen=True, slots=True)
class SearchTarget:
    id: UnitId
    scent: object


@dataclass(frozen=True, slots=True)
class Budget:
    """A budget of an Episode (M3.17): its declaration, the host's limit, and what is spent."""

    id: str
    measure: str
    form: str
    limit: float
    spent: float

    @property
    def headroom(self) -> float:
        return self.limit - self.spent


@dataclass(frozen=True, slots=True)
class Frontier:
    """What is available from a State (M3.29). A set: the order is not significant (M3.30)."""

    available: tuple[AvailableUnit, ...]
    search_targets: tuple[SearchTarget, ...]
    budgets: Mapping[str, Budget]


@dataclass(frozen=True, slots=True)
class State:
    """The disclosure state (M3.21): `disclosed` in disclosure order, `withdrawn` as a set."""

    disclosed: tuple[UnitId, ...]
    withdrawn: frozenset[UnitId]
    status: Status


class _Invalid(Exception):
    pass


# --------------------------------------------------------------------------- the index


@dataclass
class _Entry:
    """One validated extension, not yet committed."""

    under: UnitId
    units: tuple[Unit, ...]
    edges: tuple[tuple[UnitId, UnitId], ...]
    search: bool
    anc: dict[UnitId, frozenset[UnitId]]
    cov: dict[UnitId, frozenset[UnitId]]


@dataclass
class _Overlay:
    """Extensions that are validated but not committed (M4.14)."""

    entries: list[_Entry] = field(default_factory=list)
    units: dict[UnitId, Unit] = field(default_factory=dict)
    anc: dict[UnitId, frozenset[UnitId]] = field(default_factory=dict)
    cov: dict[UnitId, frozenset[UnitId]] = field(default_factory=dict)

    def add(self, e: _Entry) -> None:
        self.entries.append(e)
        for u in e.units:
            self.units[u.id] = u
        self.anc |= e.anc
        self.cov |= e.cov


class _Index:
    """The Material of one Episode. Units never change; a unit gains no ancestor after it is
    added (M3.14), so its ancestors and its covers are computed once."""

    def __init__(
        self,
        strata: Sequence[Stratum],
        finer: set[tuple[Stratum, Stratum]],
        budgets: Sequence[BudgetDeclaration],
    ) -> None:
        self.strata = set(strata)
        self.finer = finer
        self.budgets = list(budgets)
        self.units: dict[UnitId, Unit] = {}
        self.covers: dict[UnitId, Covers] = {}
        self.anc: dict[UnitId, frozenset[UnitId]] = {}
        self.cov: dict[UnitId, frozenset[UnitId]] = {}
        self.children: dict[UnitId, set[UnitId]] = {}
        self.roots: list[UnitId] = []

    # --- first Material (M4.3)
    @classmethod
    def build(cls, m: Material) -> _Index:
        finer = _closure(set(m.strata.finer_than))
        for a, b in finer:
            if a == b or (b, a) in finer:
                raise _Invalid("the strata do not form a partial order (M3.1)")
        if not set(m.strata.ids) >= {s for p in m.strata.finer_than for s in p}:
            raise _Invalid("finer_than names an unknown stratum")
        ids = [b.id for b in m.budgets]
        if not ids or len(ids) != len(set(ids)):
            raise _Invalid("no budget, or budget ids repeat (M3.17)")
        ix = cls(m.strata.ids, finer, m.budgets)
        if not ix._coarsest():
            raise _Invalid("no coarsest stratum (M3.2)")
        parents: dict[UnitId, set[UnitId]] = {}
        for u in m.units:
            if u.id in ix.units:
                raise _Invalid(f"unit id {u.id} repeats (M3.3)")
            ix._check_unit(u)
            ix.units[u.id] = u
            parents[u.id] = set()
        for f, c in m.edges:
            if f not in ix.units or c not in ix.units:
                raise _Invalid(f"edge ({f}, {c}) names an unknown unit")
            ix._check_edge(ix.units[f].stratum, ix.units[c].stratum, f, c)
            parents[f].add(c)
        for u in m.units:  # acyclic by M3.7, so this memoized walk ends
            ix._ancestors(u.id, parents)
        for u in m.units:
            ix._index(u, parents[u.id])
        ix.roots = [u.id for u in m.units if not parents[u.id]]
        if not ix.roots:
            raise _Invalid("no root (M3.9)")
        coarsest = ix._coarsest()
        for r in ix.roots:
            if ix.units[r].stratum not in coarsest:
                raise _Invalid(f"root {r} is not at a coarsest stratum (M3.9)")
        return ix

    def _coarsest(self) -> set[Stratum]:
        return {s for s in self.strata if not any((s, t) in self.finer for t in self.strata)}

    def _check_unit(self, u: Unit) -> None:
        if u.stratum not in self.strata:
            raise _Invalid(f"unit {u.id}: unknown stratum {u.stratum}")
        if set(u.cost) != {b.id for b in self.budgets}:
            raise _Invalid(
                f"unit {u.id}: needs a cost in each declared budget, and no other (M3.3)"
            )
        if any(
            not math.isfinite(c.estimate)
            or not math.isfinite(c.tolerance)
            or c.estimate < 0
            or c.tolerance < 0
            for c in u.cost.values()
        ):
            raise _Invalid(f"unit {u.id}: a cost must be finite and non-negative (M3.3)")
        if u.covers not in ("complete", "pending", "unbounded"):
            raise _Invalid(f"unit {u.id}: covers is {u.covers!r} (M3.10)")

    def _check_edge(self, sf: Stratum, sc: Stratum, f: UnitId, c: UnitId) -> None:
        if (sf, sc) not in self.finer:
            raise _Invalid(f"edge ({f}, {c}): stratum {sf} is not strictly finer than {sc} (M3.7)")

    def _ancestors(self, u: UnitId, parents: Mapping[UnitId, set[UnitId]]) -> frozenset[UnitId]:
        if u not in self.anc:
            acc: set[UnitId] = set()
            for p in parents[u]:
                acc.add(p)
                acc |= self._ancestors(p, parents)
            self.anc[u] = frozenset(acc)
        return self.anc[u]

    def _index(self, u: Unit, parents: set[UnitId]) -> None:
        a = self.anc[u.id]
        self.cov[u.id] = frozenset(p for p in a if not any(p in self.anc[q] for q in a))
        self.covers[u.id] = u.covers
        self.children.setdefault(u.id, set())
        for p in self.cov[u.id]:
            self.children.setdefault(p, set()).add(u.id)

    # --- extensions (M3.12-M3.15)
    def unit(self, u: UnitId, ov: _Overlay | None = None) -> Unit:
        return ov.units[u] if ov is not None and u in ov.units else self.units[u]

    def validate(
        self,
        under: UnitId,
        units: Sequence[Unit],
        edges: Sequence[tuple[UnitId, UnitId]],
        ov: _Overlay,
        search: bool,
    ) -> _Entry:
        new = {u.id: u for u in units}
        if len(new) != len(units):
            raise _Invalid("ids repeat in the extension")
        for u in units:
            if u.id in self.units or u.id in ov.units:
                raise _Invalid(f"unit {u.id} exists already (M3.12)")
            self._check_unit(u)
        parents: dict[UnitId, set[UnitId]] = {u: set() for u in new}
        for f, c in edges:
            if f not in new:
                raise _Invalid(f"edge ({f}, {c}): the finer end must be a new unit (M3.14)")
            if c in new:
                sc = new[c].stratum
            elif c in self.units or c in ov.units:
                sc = self.unit(c, ov).stratum
            else:
                raise _Invalid(f"edge ({f}, {c}) names an unknown unit")
            self._check_edge(new[f].stratum, sc, f, c)
            parents[f].add(c)
        anc: dict[UnitId, frozenset[UnitId]] = {}

        def walk(x: UnitId) -> frozenset[UnitId]:
            if x not in new:
                return ov.anc.get(x) or self.anc[x]
            if x not in anc:
                acc: set[UnitId] = set()
                for p in parents[x]:
                    acc.add(p)
                    acc |= walk(p)
                anc[x] = frozenset(acc)
            return anc[x]

        for nid in new:
            if not parents[nid]:
                raise _Invalid(f"unit {nid} would be a new root (M3.14)")
            if under not in walk(nid):
                raise _Invalid(f"unit {nid} does not refine {under}, the unit it extends (M6.10)")

        def anc_of(x: UnitId) -> frozenset[UnitId]:
            return anc[x] if x in anc else (ov.anc.get(x) or self.anc[x])

        cov = {
            u: frozenset(p for p in anc[u] if not any(p in anc_of(q) for q in anc[u])) for u in new
        }
        return _Entry(under, tuple(units), tuple(edges), search, anc, cov)

    def commit(self, e: _Entry) -> None:
        for u in e.units:
            self.units[u.id] = u
            self.anc[u.id] = e.anc[u.id]
        for u in e.units:
            self._index(u, set())
        if not e.search:
            self.covers[e.under] = "complete"


def _closure(pairs: set[tuple[str, str]]) -> set[tuple[str, str]]:
    c = set(pairs)
    while True:
        new = {(a, d) for (a, b) in c for (x, d) in c if b == x} - c
        if not new:
            return c
        c |= new


def _dedup[T](xs: Sequence[T]) -> list[T]:
    seen: set[T] = set()
    out: list[T] = []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


# --------------------------------------------------------------------------- the engine


class Engine:
    """One Episode, as a state machine. Use `Episode` or `AsyncEpisode`, which drive it."""

    def __init__(self, has_selector: bool) -> None:
        self.has_selector = has_selector
        self.ix: _Index
        self.limits: dict[str, float] = {}
        self.spent: dict[str, float] = {}
        self.disclosed: dict[UnitId, None] = {}  # insertion order is the disclosure order (M3.21)
        self.withdrawn: set[UnitId] = set()
        self.demands: list[Demand] = []
        self.status: Status = "open"
        self.log: list[Event] = []

    # ----------------------------------------------------------------------- open (M4.3-M4.7)
    def open(self, material: Material, limits: Mapping[str, float]) -> Step[None]:
        try:
            self.ix = _Index.build(material)
        except _Invalid as e:
            raise OpenRefused("invalid-material", str(e)) from None
        declared = {b.id for b in self.ix.budgets}
        if set(limits) != declared:
            raise OpenRefused(
                "invalid-material",
                f"limits must name each declared budget exactly: {sorted(declared)} (M3.17)",
            )
        parsed_limits = {b: float(limits[b]) for b in declared}
        if any(not math.isfinite(v) or v < 0 for v in parsed_limits.values()):
            raise OpenRefused(
                "invalid-material", "budget limits must be finite and non-negative (M3.17)"
            )
        self.limits = parsed_limits
        self.spent = {b.id: 0.0 for b in self.ix.budgets}
        for r in self.ix.roots:
            self._add(r)
        pending = [r for r in self.ix.roots if self.ix.covers[r] == "pending"]
        ov = _Overlay()
        reason = yield from self._request_extensions(pending, ov)
        if reason:
            raise OpenRefused(reason)
        self._commit(ov)
        self.log.append(EpisodeOpened(tuple(self.ix.roots), self._spent()))
        self._crossings({b: 0.0 for b in self.spent})
        self._check_stop()

    # ----------------------------------------------------------------------- apply (M4.8-M4.29)
    def apply(self, d: Demand) -> Step[list[Event]]:
        start = len(self.log)
        reason = yield from self._apply(d)
        if reason:
            self.log.append(DemandRejected(d, reason))
        return self.log[start:]

    def _apply(self, d: Demand) -> Step[Reason | None]:
        if self.status != "open":
            return "not-open"
        match d:
            case Disclose():
                return (yield from self._disclose(d))
            case Withdraw():
                return self._withdraw(d)
            case Search():
                return (yield from self._search(d))
            case Close():
                self.log.append(DemandAccepted(d))
                self.demands.append(d)
                self.status = "satisfied"
                self.log.append(EpisodeStopped("satisfied"))
                return None
        raise TypeError(f"not a Demand: {d!r}")

    def _disclose(self, d: Disclose) -> Step[Reason | None]:
        units = _dedup(d.units)
        ov = _Overlay()
        for u in units:  # M4.29: per id, unknown before not-available
            if u not in self.ix.units:
                return "unknown-unit"
            if not self._is_available(u, ov):
                return "not-available"
        if not self._fits(units, ov):
            return "wall"
        reason = yield from self._request_extensions(units, ov)
        if reason:
            return reason
        self._commit(ov)
        self._accept_and_disclose(d, units)
        return None

    def _withdraw(self, d: Withdraw) -> Reason | None:
        units = _dedup(d.units)
        roots = set(self.ix.roots)
        for u in units:  # M4.29: per id, not-disclosed before root
            if u not in self.disclosed:
                return "not-disclosed"
            if u in roots:
                return "root"
        gone = set(units)
        work = list(units)
        while work:  # M4.17: only a unit that covers a withdrawn unit can lose its last chain
            x = work.pop()
            for child in self.ix.children.get(x, ()):
                if (
                    child in self.disclosed
                    and child not in gone
                    and not (self.ix.cov[child] & (self.disclosed.keys() - gone))
                ):
                    gone.add(child)
                    work.append(child)
        order = [u for u in reversed(self.disclosed) if u in gone]  # most recently disclosed first
        before = dict(self.spent)
        self.log.append(DemandAccepted(d))
        self.demands.append(d)
        for u in order:
            del self.disclosed[u]
            self.withdrawn.add(u)
            self._recompute_spent()
            self.log.append(UnitWithdrawn(u, self._spent()))
        self._crossings(before)
        self._check_stop()
        return None

    def _search(self, d: Search) -> Step[Reason | None]:
        if d.target not in self.ix.units:
            return "unknown-unit"
        if d.target not in self.disclosed:
            return "not-disclosed"
        if self.ix.covers[d.target] != "unbounded":
            return "not-a-search-target"
        if not self.has_selector:
            return "no-selector"
        reply = yield SearchRequest(self.ix.units[d.target], d.query, d.count)
        if isinstance(reply, PluginFailed):
            return "search-failed"
        if not isinstance(reply, SearchResult):
            return "search-failed"
        if len(reply.hits) > d.count:
            return "too-many-hits"
        new = [h for h in reply.hits if h.id not in self.ix.units]
        new_ids = {h.id for h in new}
        edges = [e for e in reply.edges if e[0] in new_ids]  # M4.21: drop the edges of dropped hits
        ov = _Overlay()
        try:
            ov.add(self.ix.validate(d.target, new, edges, ov, search=True))
        except _Invalid:
            return "search-invalid"
        take: list[UnitId] = []
        if d.disclose:  # M4.22: the full disclose of the hits that are available
            take = _dedup([h.id for h in reply.hits if self._is_available(h.id, ov)])
            if not self._fits(take, ov):
                return "wall"
            reason = yield from self._request_extensions(take, ov)
            if reason:
                return reason
        self._commit(ov)
        if d.disclose:
            self._accept_and_disclose(d, take)
        else:
            self.log.append(DemandAccepted(d))
            self.demands.append(d)
            self._check_stop()
        return None

    # ----------------------------------------------------------------------- shared steps
    def _request_extensions(self, units: Sequence[UnitId], ov: _Overlay) -> Step[Reason | None]:
        """M4.14: request the extension of each pending unit, in order; validate each against
        the Material and the extensions buffered so far. Commit nothing."""
        for u in units:
            unit = self.ix.unit(u, ov)
            if (self.ix.covers.get(u) or unit.covers) != "pending":
                continue
            reply = yield ExtendRequest(unit)
            if isinstance(reply, PluginFailed) or not isinstance(reply, Extension):
                return "extension-failed"
            try:
                ov.add(self.ix.validate(u, reply.units, reply.edges, ov, search=False))
            except _Invalid:
                return "extension-invalid"
        return None

    def _commit(self, ov: _Overlay) -> None:
        for e in ov.entries:
            self.ix.commit(e)
            self.log.append(MaterialExtended(e.units, e.edges))

    def _accept_and_disclose(self, d: Demand, units: Sequence[UnitId]) -> None:
        before = dict(self.spent)
        self.log.append(DemandAccepted(d))
        self.demands.append(d)
        for u in units:
            self._add(u)
            self.log.append(UnitDisclosed(u, self._spent()))
        self._crossings(before)
        self._check_stop()

    def _add(self, u: UnitId) -> None:
        self.withdrawn.discard(u)
        self.disclosed[u] = None
        self._recompute_spent()

    def _recompute_spent(self) -> None:
        """M3.25: spent equals the sum over disclosed (avoids float drift on withdraw)."""
        for b in self.ix.budgets:
            self.spent[b.id] = math.fsum(
                self.ix.units[u].cost[b.id].estimate for u in self.disclosed
            )

    def _is_available(self, u: UnitId, ov: _Overlay) -> bool:
        """M3.28: not disclosed, not a root, and covers at least one disclosed unit."""
        cov = ov.cov.get(u) if u in ov.cov else self.ix.cov.get(u)
        return (
            u not in self.disclosed
            and cov is not None
            and bool(cov)
            and any(p in self.disclosed for p in cov)
        )

    def _available(self) -> list[UnitId]:
        seen: dict[UnitId, None] = {}
        for p in self.disclosed:
            for c in self.ix.children.get(p, ()):
                if c not in self.disclosed:
                    seen[c] = None
        return list(seen)

    def _fits(self, units: Sequence[UnitId], ov: _Overlay) -> bool:
        """M4.13: every wall holds for the sum over the set."""
        for b in self.ix.budgets:
            if b.form == "wall":
                total = math.fsum(
                    self.ix.unit(u, ov).cost[b.id].estimate for u in (*self.disclosed, *units)
                )
                if total > self.limits[b.id]:
                    return False
        return True

    def _crossings(self, before: Mapping[str, float]) -> None:
        for b in self.ix.budgets:
            lim = self.limits[b.id]
            if b.form == "gradient" and (before[b.id] > lim) != (self.spent[b.id] > lim):
                self.log.append(LimitCrossed(b.id, self.spent[b.id]))

    def _targets(self) -> list[UnitId]:
        return [u for u in self.disclosed if self.ix.covers[u] == "unbounded"]

    def _check_stop(self) -> None:
        """M4.26-M4.28."""
        if self.status != "open":
            return
        available = self._available()
        if not available and all(self.ix.covers[u] == "complete" for u in self.disclosed):
            self.status = "complete"
        elif (
            not any(self._fits([u], _Overlay()) for u in available)
            and len(self.disclosed) == len(self.ix.roots)
            and not self._targets()
        ):
            self.status = "exhausted"
        else:
            return
        self.log.append(EpisodeStopped(self.status))

    def _spent(self) -> dict[str, float]:
        return {b.id: self.spent[b.id] for b in self.ix.budgets}

    # ----------------------------------------------------------------------- views
    def frontier(self) -> Frontier:
        return Frontier(
            available=tuple(
                AvailableUnit(
                    u, self.ix.units[u].scent, self.ix.units[u].stratum, self.ix.units[u].cost
                )
                for u in self._available()
            ),
            search_targets=tuple(SearchTarget(u, self.ix.units[u].scent) for u in self._targets()),
            budgets={
                b.id: Budget(b.id, b.measure, b.form, self.limits[b.id], self.spent[b.id])
                for b in self.ix.budgets
            },
        )

    def state(self) -> State:
        return State(tuple(self.disclosed), frozenset(self.withdrawn), self.status)

    def unit(self, u: UnitId) -> Unit:
        return replace(self.ix.units[u], covers=self.ix.covers[u])

    def refines(self, u: UnitId, v: UnitId) -> bool:
        """True when unit `u` refines unit `v` in this Episode's current Material."""
        return v in self.ix.anc.get(u, ())
