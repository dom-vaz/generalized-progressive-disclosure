"""JSON forms of the data of the manifest, as the schemas of `spec/schemas/` define them.

A host uses these to save a Material and an Event Log, and to load them for `Episode.replay`.
"""

from __future__ import annotations

from typing import Any, cast

from .core import Frontier, State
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
    UnitDisclosed,
    UnitWithdrawn,
    Withdraw,
)
from .model import BudgetDeclaration, Cost, Covers, Form, Material, Strata, Unit

type JSON = Any


def unit_to_json(u: Unit) -> JSON:
    d: dict[str, JSON] = {
        "id": u.id,
        "stratum": u.stratum,
        "scent": u.scent,
        "cost": {b: {"estimate": c.estimate, "tolerance": c.tolerance} for b, c in u.cost.items()},
        "covers": u.covers,
    }
    if u.payload is not None:
        d["payload"] = u.payload
    return d


def unit_from_json(d: JSON) -> Unit:
    return Unit(
        d["id"],
        d["stratum"],
        d["scent"],
        {b: Cost(c["estimate"], c["tolerance"]) for b, c in d["cost"].items()},
        cast(Covers, d["covers"]),
        d.get("payload"),
    )


def _edges(es: JSON) -> tuple[tuple[str, str], ...]:
    return tuple((f, c) for f, c in es)


def material_to_json(m: Material) -> JSON:
    return {
        "strata": {"ids": list(m.strata.ids), "finer_than": [list(p) for p in m.strata.finer_than]},
        "budgets": [{"id": b.id, "measure": b.measure, "form": b.form} for b in m.budgets],
        "units": [unit_to_json(u) for u in m.units],
        "edges": [list(e) for e in m.edges],
    }


def material_from_json(d: JSON) -> Material:
    return Material(
        Strata(tuple(d["strata"]["ids"]), tuple((a, b) for a, b in d["strata"]["finer_than"])),
        tuple(
            BudgetDeclaration(b["id"], b["measure"], cast(Form, b["form"])) for b in d["budgets"]
        ),
        tuple(unit_from_json(u) for u in d["units"]),
        _edges(d["edges"]),
    )


def demand_to_json(d: Demand) -> JSON:
    match d:
        case Disclose(units):
            return {"kind": "disclose", "units": list(units)}
        case Withdraw(units):
            return {"kind": "withdraw", "units": list(units)}
        case Search(target, query, count, disclose):
            out: dict[str, JSON] = {
                "kind": "search",
                "target": target,
                "query": query,
                "count": count,
            }
            if disclose:
                out["disclose"] = True
            return out
        case Close():
            return {"kind": "close"}


def demand_from_json(d: JSON) -> Demand:
    kind = d["kind"]
    if kind == "disclose":
        return Disclose(tuple(d["units"]))
    if kind == "withdraw":
        return Withdraw(tuple(d["units"]))
    if kind == "search":
        return Search(d["target"], d["query"], d["count"], bool(d.get("disclose", False)))
    if kind == "close":
        return Close()
    raise ValueError(f"unknown demand kind {kind!r}")


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else x


def _spent(s: Any) -> JSON:
    return {b: _num(v) for b, v in s.items()}


def event_to_json(e: Event) -> JSON:
    match e:
        case EpisodeOpened(roots, spent):
            return {"event": "episode_opened", "roots": list(roots), "spent": _spent(spent)}
        case DemandAccepted(demand):
            return {"event": "demand_accepted", "demand": demand_to_json(demand)}
        case DemandRejected(demand, reason):
            return {"event": "demand_rejected", "demand": demand_to_json(demand), "reason": reason}
        case UnitDisclosed(unit, spent):
            return {"event": "unit_disclosed", "unit": unit, "spent": _spent(spent)}
        case UnitWithdrawn(unit, spent):
            return {"event": "unit_withdrawn", "unit": unit, "spent": _spent(spent)}
        case MaterialExtended(units, edges):
            return {
                "event": "material_extended",
                "units": [unit_to_json(u) for u in units],
                "edges": [list(x) for x in edges],
            }
        case LimitCrossed(budget, spent):
            return {"event": "limit_crossed", "budget": budget, "spent": _num(spent)}
        case EpisodeStopped(status):
            return {"event": "episode_stopped", "status": status}


def event_from_json(d: JSON) -> Event:
    k = d["event"]
    if k == "episode_opened":
        return EpisodeOpened(tuple(d["roots"]), dict(d["spent"]))
    if k == "demand_accepted":
        return DemandAccepted(demand_from_json(d["demand"]))
    if k == "demand_rejected":
        return DemandRejected(demand_from_json(d["demand"]), cast(Reason, d["reason"]))
    if k == "unit_disclosed":
        return UnitDisclosed(d["unit"], dict(d["spent"]))
    if k == "unit_withdrawn":
        return UnitWithdrawn(d["unit"], dict(d["spent"]))
    if k == "material_extended":
        return MaterialExtended(tuple(unit_from_json(u) for u in d["units"]), _edges(d["edges"]))
    if k == "limit_crossed":
        return LimitCrossed(d["budget"], d["spent"])
    if k == "episode_stopped":
        return EpisodeStopped(d["status"])
    raise ValueError(f"unknown event {k!r}")


def frontier_to_json(f: Frontier) -> JSON:
    return {
        "available": [
            {
                "id": a.id,
                "scent": a.scent,
                "stratum": a.stratum,
                "cost": {
                    b: {"estimate": c.estimate, "tolerance": c.tolerance} for b, c in a.cost.items()
                },
            }
            for a in f.available
        ],
        "search_targets": [{"id": t.id, "scent": t.scent} for t in f.search_targets],
        "budgets": {
            b.id: {
                "spent": _num(b.spent),
                "limit": _num(b.limit),
                "form": b.form,
                "headroom": _num(b.headroom),
            }
            for b in f.budgets.values()
        },
    }


def state_to_json(s: State) -> JSON:
    return {"disclosed": list(s.disclosed), "withdrawn": sorted(s.withdrawn), "status": s.status}
