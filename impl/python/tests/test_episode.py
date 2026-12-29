"""Tests of the Python surface that the conformance suite does not reach."""

import json
from typing import Any

import progressive_disclosure as pd
import pytest
from progressive_disclosure import codec


def scripted(case: dict[str, Any]) -> tuple[Any, Any]:
    plugins = case.get("plugins", {})
    ext = {k: list(v) for k, v in plugins.get("extend", {}).items()}
    hits = list(plugins.get("search", []))

    class P:
        def extend(self, unit: pd.Unit) -> pd.Extension:
            r = ext[unit.id].pop(0)
            if r.get("fail"):
                raise RuntimeError("fail")
            return pd.Extension(
                tuple(map(codec.unit_from_json, r["units"])), tuple(map(tuple, r["edges"]))
            )

    class S:
        def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:
            r = hits.pop(0)
            if r.get("fail"):
                raise RuntimeError("fail")
            return pd.SearchResult(
                tuple(map(codec.unit_from_json, r["hits"])), tuple(map(tuple, r["edges"]))
            )

    return P(), (S() if plugins.get("selector") else None)


def run(case: dict[str, Any]) -> pd.Episode | None:
    provider, selector = scripted(case)
    try:
        ep = pd.Episode.open(
            codec.material_from_json(case["material"]),
            case["limits"],
            provider=provider,
            selector=selector,
        )
    except pd.OpenRefused:
        return None
    for step in case["steps"]:
        if "apply" in step:
            ep.apply(codec.demand_from_json(step["apply"]))
    return ep


def test_replay_rebuilds_every_case(case: dict[str, Any]) -> None:
    """M5.3: the first Material, the limits, and the Event Log rebuild the State."""
    ep = run(case)
    if ep is None:
        pytest.skip("open is refused")
    again = pd.Episode.replay(codec.material_from_json(case["material"]), case["limits"], ep.events)
    assert again.state == ep.state
    assert again.frontier() == ep.frontier()


def test_events_survive_json(case: dict[str, Any]) -> None:
    ep = run(case)
    if ep is None:
        pytest.skip("open is refused")
    js = json.loads(json.dumps([codec.event_to_json(e) for e in ep.events]))
    assert [codec.event_from_json(e) for e in js] == list(ep.events)


def test_replay_detects_a_forged_log() -> None:
    case = json.loads(
        (
            pytest.importorskip("pathlib").Path(__file__).resolve().parents[3]
            / "spec/conformance/cases/withdraw-cascade.json"
        ).read_text()
    )
    ep = run(case)
    assert ep is not None
    forged = list(ep.events)
    i = next(i for i, e in enumerate(forged) if isinstance(e, pd.UnitWithdrawn))
    forged[i], forged[i + 1] = forged[i + 1], forged[i]
    with pytest.raises(pd.ReplayMismatch):
        pd.Episode.replay(codec.material_from_json(case["material"]), case["limits"], forged)


def _corpus() -> tuple[pd.Material, pd.Unit, pd.Unit]:
    t = pd.Unit("t", "T", "corpus", {"n": pd.Cost(0)}, "unbounded")
    d2 = pd.Unit("d2", "S0", "d2", {"n": pd.Cost(10)})
    d3 = pd.Unit("d3", "S0", "d3", {"n": pd.Cost(12)})
    m = pd.Material(pd.Strata.chain("T", "S0"), (pd.BudgetDeclaration("n", "n", "wall"),), (t,))
    return m, d2, d3


def test_replay_of_a_search_that_rediscloses_an_existing_hit() -> None:
    """F-11: the second search returns d2, which exists and is withdrawn. Its disclosure is in
    no material_extended event, only in unit_disclosed; replay must still rebuild it."""
    m, d2, d3 = _corpus()
    replies = [
        pd.SearchResult((d2,), (("d2", "t"),)),
        pd.SearchResult((d2, d3), (("d2", "t"), ("d3", "t"))),
    ]

    class S:
        def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:
            return replies.pop(0)

    ep = pd.Episode.open(m, {"n": 100}, selector=S())
    ep.apply(pd.Search("t", "q", 1, disclose=True))
    ep.apply(pd.Withdraw(("d2",)))
    ep.apply(pd.Search("t", "q", 2, disclose=True))
    assert ep.state.disclosed == ("t", "d2", "d3")
    assert pd.Episode.replay(m, {"n": 100}, ep.events).state == ep.state


def test_material_is_a_value() -> None:
    """M3.16: growth in one Episode changes neither the input nor another Episode."""
    root = pd.Unit("r", "S0", "r", {"n": pd.Cost(1)}, "pending")
    m = pd.Material(pd.Strata.chain("S0", "S1"), (pd.BudgetDeclaration("n", "n", "wall"),), (root,))

    class P:
        def __init__(self, child: str) -> None:
            self.child = child

        def extend(self, unit: pd.Unit) -> pd.Extension:
            return pd.Extension(
                (pd.Unit(self.child, "S1", "c", {"n": pd.Cost(1)}),), ((self.child, "r"),)
            )

    a = pd.Episode.open(m, {"n": 10}, provider=P("a"))
    b = pd.Episode.open(m, {"n": 10}, provider=P("b"))
    assert [u.id for u in a.frontier().available] == ["a"]
    assert [u.id for u in b.frontier().available] == ["b"]
    assert m.units == (root,)
    assert a.unit("r").covers == "complete" and m.units[0].covers == "pending"


def test_a_plugin_that_raises_rejects_the_demand() -> None:
    root = pd.Unit("r", "S0", "r", {"n": pd.Cost(1)})
    kid = pd.Unit("k", "S1", "k", {"n": pd.Cost(1)}, "pending")
    m = pd.Material(
        pd.Strata.chain("S0", "S1", "S2"),
        (pd.BudgetDeclaration("n", "n", "wall"),),
        (root, kid),
        (("k", "r"),),
    )

    class Broken:
        def extend(self, unit: pd.Unit) -> pd.Extension:
            raise OSError("the store is down")

    ep = pd.Episode.open(m, {"n": 10}, provider=Broken())
    events = ep.apply(pd.Disclose(("k",)))
    assert events == [pd.DemandRejected(pd.Disclose(("k",)), "extension-failed")]
    assert ep.state.disclosed == ("r",)


def test_open_refusal_has_a_code() -> None:
    m = pd.Material(pd.Strata.chain("S0"), (pd.BudgetDeclaration("n", "n", "wall"),), ())
    with pytest.raises(pd.OpenRefused) as e:
        pd.Episode.open(m, {"n": 1})
    assert e.value.reason == "invalid-material"


def test_material_refines() -> None:
    m, _, _ = _corpus()
    x = pd.Unit("x", "S0", "x", {"n": pd.Cost(1)})
    m2 = pd.Material(m.strata, m.budgets, (*m.units, x), (("x", "t"),))
    assert m2.refines("x", "t") and not m2.refines("t", "x")


async def test_async_surface_matches_sync(case: dict[str, Any]) -> None:
    sync = run(case)
    if sync is None:
        pytest.skip("open is refused")
    provider, selector = scripted(case)

    class AP:
        async def extend(self, unit: pd.Unit) -> pd.Extension:
            return provider.extend(unit)

    class AS:
        async def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:
            return selector.search(target, query, count)

    ep = await pd.AsyncEpisode.open(
        codec.material_from_json(case["material"]),
        case["limits"],
        provider=AP(),
        selector=AS() if selector else None,
    )
    for step in case["steps"]:
        if "apply" in step:
            await ep.apply(codec.demand_from_json(step["apply"]))
    assert ep.events == sync.events


def test_float_budget_has_no_drift_across_withdraw_cycles() -> None:
    """M3.25: spent is recomputed from disclosed so repeated float withdraw cycles do not drift."""
    m = pd.Material(
        pd.Strata.chain("S0", "S1"),
        (pd.BudgetDeclaration("sec", "seconds", "wall"),),
        units=(
            pd.Unit("r", "S0", "root", {"sec": pd.Cost(0.0)}),
            pd.Unit("a", "S1", "a", {"sec": pd.Cost(0.1)}),
            pd.Unit("b", "S1", "b", {"sec": pd.Cost(0.2)}),
            pd.Unit("c", "S1", "c", {"sec": pd.Cost(0.3)}),
            pd.Unit("d", "S1", "d", {"sec": pd.Cost(0.9)}),  # keeps the episode open
        ),
        edges=(("a", "r"), ("b", "r"), ("c", "r"), ("d", "r")),
    )
    ep = pd.Episode.open(m, {"sec": 1.0})
    for _ in range(25):
        ep.apply(pd.Disclose(("a", "b")))
        ep.apply(pd.Disclose(("c",)))
        ep.apply(pd.Withdraw(("a",)))
        ep.apply(pd.Withdraw(("b", "c")))
        assert ep.frontier().budgets["sec"].spent == 0.0


def test_episode_exposes_accepted_demands_and_grown_refines() -> None:
    """M3.26: Episode tracks accepted demands in order, and refines queries the grown Material."""
    root = pd.Unit("r", "S0", "root", {"n": pd.Cost(1)}, "pending")
    m = pd.Material(
        pd.Strata.chain("S0", "S1", "S2"),
        (pd.BudgetDeclaration("n", "n", "wall"),),
        (root,),
    )

    class P:
        def extend(self, unit: pd.Unit) -> pd.Extension:
            if unit.id == "r":
                return pd.Extension(
                    (pd.Unit("a", "S1", "a", {"n": pd.Cost(2)}, "pending"),),
                    (("a", "r"),),
                )
            return pd.Extension(
                (pd.Unit("b", "S2", "b", {"n": pd.Cost(3)}, "complete"),),
                (("b", "a"),),
            )

    ep = pd.Episode.open(m, {"n": 10}, provider=P())
    ep.apply(pd.Disclose(("no-such-unit",)))  # rejected: must not appear in demands
    ep.apply(pd.Disclose(("a",)))
    ep.apply(pd.Disclose(("b",)))
    assert ep.demands == (pd.Disclose(("a",)), pd.Disclose(("b",)))
    assert ep.refines("a", "r")
    assert ep.refines("b", "a")
    assert ep.refines("b", "r")
    assert not ep.refines("r", "b")


async def test_async_episode_replay_rebuilds_state() -> None:
    m, d2, d3 = _corpus()
    replies = [
        pd.SearchResult((d2,), (("d2", "t"),)),
        pd.SearchResult((d2, d3), (("d2", "t"), ("d3", "t"))),
    ]

    class AS:
        async def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:
            return replies.pop(0)

    ep = await pd.AsyncEpisode.open(m, {"n": 100}, selector=AS())
    await ep.apply(pd.Search("t", "q", 1, disclose=True))
    await ep.apply(pd.Withdraw(("d2",)))
    await ep.apply(pd.Search("t", "q", 2, disclose=True))
    rebuilt = await pd.AsyncEpisode.replay(m, {"n": 100}, ep.events)
    assert rebuilt.state == ep.state
    assert rebuilt.demands == ep.demands


@pytest.mark.parametrize("bad_val", [float("nan"), float("inf"), float("-inf"), -1.0])
def test_open_refuses_nonfinite_or_negative_costs_and_limits(bad_val: float) -> None:
    """M3.3, M3.17, M4.3: costs and budget limits must be finite and non-negative."""
    good_root = pd.Unit("r", "S0", "r", {"n": pd.Cost(1.0)})
    good_mat = pd.Material(
        pd.Strata.chain("S0"),
        (pd.BudgetDeclaration("n", "n", "wall"),),
        (good_root,),
    )
    with pytest.raises(pd.OpenRefused) as exc_lim:
        pd.Episode.open(good_mat, {"n": bad_val})
    assert exc_lim.value.reason == "invalid-material"

    bad_cost_mat = pd.Material(
        pd.Strata.chain("S0"),
        (pd.BudgetDeclaration("n", "n", "wall"),),
        (pd.Unit("r", "S0", "r", {"n": pd.Cost(bad_val)}),),
    )
    with pytest.raises(pd.OpenRefused) as exc_cost:
        pd.Episode.open(bad_cost_mat, {"n": 10.0})
    assert exc_cost.value.reason == "invalid-material"


def test_open_refuses_mismatched_budget_limits() -> None:
    root = pd.Unit("r", "S0", "r", {"n": pd.Cost(1.0)})
    mat = pd.Material(
        pd.Strata.chain("S0"),
        (pd.BudgetDeclaration("n", "n", "wall"),),
        (root,),
    )
    with pytest.raises(pd.OpenRefused) as exc:
        pd.Episode.open(mat, {"wrong": 10.0})
    assert exc.value.reason == "invalid-material"
