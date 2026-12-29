"""The data model of the manifest (Section 3): values that a host and a plug-in pass to the core."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

type Stratum = str
"""A level of resolution (M3.1). Strata are labels; their order is declared by `Strata`."""

type UnitId = str
"""The identity of a Unit (M3.3). The manifest leaves the type open; here it is a str."""

type Covers = Literal["complete", "pending", "unbounded"]
type Form = Literal["wall", "gradient"]


@dataclass(frozen=True, slots=True)
class Cost:
    """The cost of a unit in one budget: an estimate and its tolerance (M3.3)."""

    estimate: float
    tolerance: float = 0


@dataclass(frozen=True, slots=True)
class Unit:
    """The smallest addressable item of material (M3.3).

    `scent` and `payload` are opaque to the core (M3.4). `payload` is optional: it is used
    only by the default Payload Source, which returns what is stored here.
    """

    id: UnitId
    stratum: Stratum
    scent: object
    cost: Mapping[str, Cost]
    covers: Covers = "complete"
    payload: object = None


@dataclass(frozen=True, slots=True)
class Strata:
    """The declared strata and the relation "is finer than" (M3.1)."""

    ids: tuple[Stratum, ...]
    finer_than: tuple[tuple[Stratum, Stratum], ...] = ()

    @classmethod
    def chain(cls, *ids: Stratum) -> Strata:
        """Strata in a line, coarsest first."""
        return cls(tuple(ids), tuple((ids[i + 1], ids[i]) for i in range(len(ids) - 1)))


@dataclass(frozen=True, slots=True)
class BudgetDeclaration:
    """A budget as the Material declares it (M3.17): the host gives the limit at `open`."""

    id: str
    measure: str
    form: Form


@dataclass(frozen=True, slots=True)
class Material:
    """The first Material of an episode (M3.5). It is a value (M3.16): an Episode copies what
    it needs, and growth in one Episode never changes this object."""

    strata: Strata
    budgets: tuple[BudgetDeclaration, ...]
    units: tuple[Unit, ...]
    edges: tuple[tuple[UnitId, UnitId], ...] = field(default=())

    def refines(self, u: UnitId, v: UnitId) -> bool:
        """True when unit `u` refines unit `v` in this Material (the normative relation)."""
        parents: dict[UnitId, list[UnitId]] = {}
        for f, c in self.edges:
            parents.setdefault(f, []).append(c)
        stack, seen = list(parents.get(u, ())), set()
        while stack:
            x = stack.pop()
            if x == v:
                return True
            if x not in seen:
                seen.add(x)
                stack.extend(parents.get(x, ()))
        return False
