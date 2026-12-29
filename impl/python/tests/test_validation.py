"""Worked domain validation: three distinct domain plug-in sets on an unchanged core.

Each episode is recorded through wrapping plug-ins and turned into a conformance-shaped case.
The case is then judged by the invariant checker of the conformance runner, which shares no
code with the core. So "the domain works" means: the manifest's rules hold, as an independent
reader of the manifest checks them.
"""

from __future__ import annotations

import importlib.util
import itertools
import math
import pathlib
from typing import Any

import progressive_disclosure as pd
import pytest
from progressive_disclosure import codec
from progressive_disclosure_retrieval import Corpus
from progressive_disclosure_timeseries import SeriesProvider, ZoomHost, contradicts

ROOT = pathlib.Path(__file__).resolve().parents[3]
RUNNER = ROOT / "tools" / "conformance-runner" / "runner.py"
_spec = importlib.util.spec_from_file_location("runner", RUNNER)
assert _spec and _spec.loader
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)


class Recorder:
    """Wraps a Material Provider and a Selector, and records each call and its reply."""

    def __init__(self, provider: Any, selector: Any = None) -> None:
        self.provider, self.selector = provider, selector
        self.extend_log: dict[str, list[Any]] = {}
        self.search_log: list[Any] = []

    def extend(self, unit: pd.Unit) -> pd.Extension:
        try:
            r = self.provider.extend(unit)
        except Exception:
            self.extend_log.setdefault(unit.id, []).append({"fail": True})
            raise
        units = [codec.unit_to_json(u) for u in r.units]
        self.extend_log.setdefault(unit.id, []).append(
            {"units": units, "edges": [list(e) for e in r.edges]}
        )
        return r

    def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:
        r = self.selector.search(target, query, count)
        self.search_log.append(
            {"hits": [codec.unit_to_json(u) for u in r.hits], "edges": [list(e) for e in r.edges]}
        )
        return r


class Recording:
    """An Episode whose every step is kept, to be checked afterward."""

    def __init__(
        self, material: pd.Material, limits: dict[str, float], provider: Any, selector: Any = None
    ) -> None:
        self.rec = Recorder(provider, selector)
        self.material, self.limits = material, limits
        self.ep = pd.Episode.open(
            material, limits, provider=self.rec, selector=self.rec if selector else None
        )
        self.open_events = [codec.event_to_json(e) for e in self.ep.events]
        self.steps: list[dict[str, Any]] = []
        real = self.ep.apply

        def apply(demand: pd.Demand) -> list[pd.Event]:
            events = real(demand)
            self.steps.append(
                {
                    "apply": codec.demand_to_json(demand),
                    "events": [codec.event_to_json(e) for e in events],
                }
            )
            return events

        self.ep.apply = apply  # type: ignore[method-assign]

    def snapshot(self) -> None:
        self.steps.append({"frontier": codec.frontier_to_json(self.ep.frontier())})
        self.steps.append({"state": codec.state_to_json(self.ep.state)})

    def check(self) -> None:
        """Judge the whole episode with the conformance runner's invariant checker, and
        rebuild it by replay (M5.3)."""
        self.snapshot()
        case = {
            "id": "recorded",
            "title": "",
            "covers": ["M1.1"],
            "material": codec.material_to_json(self.material),
            "limits": self.limits,
            "plugins": {
                "selector": self.rec.selector is not None,
                "extend": self.rec.extend_log,
                "search": self.rec.search_log,
            },
            "open": {"events": self.open_events},
            "steps": self.steps,
        }
        runner.Checker(case).run(case["open"], case["steps"])
        again = pd.Episode.replay(self.material, self.limits, self.ep.events)
        assert again.state == self.ep.state


# --------------------------------------------------------------------------- retrieval

DOCS = {
    "refunds": """# Refund policy

This policy says when a customer can get money back.

## Physical goods

A customer can return a physical product within 30 days, unused and in its box.

## Digital goods

A customer can ask for a refund of a digital product within 14 days, if they did not
download it.

After a download, we refund only if the product does not work.

### Subscriptions

A subscription can be canceled at any time. We refund the unused part of the month.

## Exceptions

We do not refund gift cards, or a product bought in a final sale.
""",
    "shipping": """# Shipping policy

We ship to most countries. Delivery takes three to ten days.

## Costs

Delivery is free above 50 euro. A return of a physical product costs the customer.
""",
    "licenses": """# Digital goods licenses

A license lets one person use a digital product on three devices.

## Transfer

A license cannot be transferred. A refund ends the license.
""",
    "privacy": """# Privacy policy

We keep an order for ten years, because the law says so. We never sell data.
""",
    "subscriptions": """# Subscription terms

A subscription renews each month. A customer can cancel before the renewal date.

## Refunds of subscriptions

We refund the unused days of the current month, if the customer asks within 14 days.
""",
}


def test_search_is_deterministic_and_spends_nothing() -> None:
    corpus = Corpus(DOCS)
    rec = Recording(corpus.build(), {"words": 200}, corpus, corpus)
    rec.ep.apply(pd.Search("corpus", "refund digital goods", 3))
    f = rec.ep.frontier()
    best = next(u for u in f.available if "(rank 1 of" in str(u.scent))  # F-13: rank is scent
    assert best.id == corpus.index.rank("refund digital goods")[0][0] + ":doc"
    assert len(f.available) == 3
    assert f.budgets["words"].spent == 0
    assert [t.id for t in f.search_targets] == ["corpus"]
    rec.check()


def test_a_retrieval_episode_on_an_unchanged_core() -> None:
    corpus = Corpus(DOCS)
    rec = Recording(corpus.build(), {"words": 120}, corpus, corpus)
    ep = rec.ep
    assert ep.status == "open"  # F-6: a search target keeps a corpus episode open
    ep.apply(pd.Search("corpus", "refund digital goods", 3))
    ep.apply(pd.Disclose(("refunds:doc",)))
    avail = {u.id for u in ep.frontier().available}
    assert "refunds:refund-policy" in avail
    ep.apply(pd.Disclose(("refunds:refund-policy",)))
    ep.apply(pd.Disclose(("refunds:refund-policy/digital-goods",)))
    text = "refunds:refund-policy/digital-goods#text"
    assert text in {u.id for u in ep.frontier().available}
    ep.apply(pd.Disclose((text,)))
    before = ep.frontier().budgets["words"].spent
    # a second, mid-episode search that discloses its hits at once
    events = ep.apply(pd.Search("corpus", "cancel subscription renewal", 1, disclose=True))
    if isinstance(events[-1], pd.DemandRejected):
        assert events[-1].reason == "wall"
        ep.apply(pd.Withdraw((text,)))  # evict, then retry
        ep.apply(pd.Search("corpus", "cancel subscription renewal", 1, disclose=True))
    assert "subscriptions:doc" in ep.state.disclosed
    assert ep.frontier().budgets["words"].spent <= 120
    assert before > 0
    ep.apply(pd.Close())
    assert ep.status == "satisfied"
    rec.check()


def test_retrieval_obligations_o3_o4() -> None:
    """O-3: cost is the word count of the payload. O-4: an extension holds every cover."""
    corpus = Corpus(DOCS)
    for name, md in corpus.docs.items():
        stack = [md.build().units[0]]
        while stack:
            u = stack.pop()
            assert u.cost["words"].estimate == len(str(corpus.payload(u.id)).split())
            if u.covers == "pending":
                ext = corpus.extend(u)
                assert sorted(x.id for x in ext.units) == sorted(md.all_covers(u.id)), name
                stack.extend(ext.units)


# --------------------------------------------------------------------------- time series


def series() -> SeriesProvider:
    values = [10 + 5 * math.sin(i / 90) + (i % 17) / 10 for i in range(1440)]
    return SeriesProvider(values, sizes=[1440, 60, 10, 1])


def test_zoom_host_infers_every_demand() -> None:
    """Push-shaped viewport host over a numeric (non-text) payload."""
    s = series()
    rec = Recording(s.build(), {"rows": 120}, s)
    host = ZoomHost(rec.ep, s, pixels=48)

    day = host.show(0, 1440)
    assert len(day) == 24 and all(r.end - r.start == 60 for r in day)

    half_hour = host.show(600, 630)
    assert len(half_hour) == 30 and all(r.end - r.start == 1 for r in half_hour)

    host.show(1200, 1230)
    spent = rec.ep.frontier().budgets["rows"].spent
    elsewhere = host.show(300, 330)  # the wall forces eviction of detail outside the viewport
    assert len(elsewhere) == 30
    assert rec.ep.frontier().budgets["rows"].spent <= 120
    assert any(isinstance(e, pd.UnitWithdrawn) for e in rec.ep.events)
    assert spent > 60
    # the host made every demand from a viewport: only disclose and withdraw, never a search
    kinds = {step["apply"]["kind"] for step in rec.steps if "apply" in step}
    assert kinds == {"disclose", "withdraw"}
    rec.check()


def test_rows_cover_the_viewport_without_overlap() -> None:
    s = series()
    ep = pd.Episode.open(s.build(), {"rows": 200}, provider=s)
    host = ZoomHost(ep, s, pixels=48)
    host.show(0, 1440)
    rows = host.show(590, 640)
    assert rows[0].start <= 590 and rows[-1].end >= 640
    assert all(a.end == b.start for a, b in itertools.pairwise(rows))


def test_time_series_obligations_o2_o3_o4() -> None:
    """O-2 is testable here for the first time: an aggregate can be checked against a finer one."""
    s = series()
    stack = [s.build().units[0]]
    pairs = 0
    while stack:
        u = stack.pop()
        assert u.cost["rows"].estimate == 1  # O-3: one aggregate is one row
        if u.covers == "pending":
            ext = s.extend(u)
            assert sorted(x.id for x in ext.units) == sorted(s.all_covers(u.id))  # O-4
            for k in ext.units:
                assert not contradicts(s.payload(u.id), s.payload(k.id))  # O-2
                pairs += 1
            if u.stratum != "size-10":  # the minute level is large; the rest proves the rule
                stack.extend(ext.units)
    assert pairs > 24


def test_contradicts_detects_a_false_summary() -> None:
    coarse = {"start": 0, "end": 10, "min": 1.0, "max": 5.0, "mean": 3.0, "n": 10}
    low = {"start": 0, "end": 5, "min": 0.5, "max": 4.0, "mean": 2.0, "n": 5}
    inside = {"start": 0, "end": 5, "min": 1.0, "max": 4.0, "mean": 2.0, "n": 5}
    assert contradicts(coarse, low)
    assert not contradicts(coarse, inside)


@pytest.mark.parametrize("limit", [30, 60, 120])
def test_the_zoom_host_never_passes_the_wall(limit: int) -> None:
    s = series()
    rec = Recording(s.build(), {"rows": limit}, s)
    host = ZoomHost(rec.ep, s, pixels=48)
    for t0, t1 in [(0, 1440), (600, 630), (0, 1440), (1300, 1330), (10, 40), (700, 760)]:
        host.show(t0, t1)
        assert rec.ep.frontier().budgets["rows"].spent <= limit
    rec.check()
