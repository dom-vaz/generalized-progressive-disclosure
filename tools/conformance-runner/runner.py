#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema>=4.18", "referencing>=0.30"]
# ///
"""Conformance runner for the Progressive Disclosure manifest.

This is a tool, not part of the specification. The normative sources are
spec/manifest.md and spec/conformance/. Where this runner disagrees with them, the
runner has a defect.

Modes:
  self-check                   Validate every case against its schema, and run the
                               invariant checker over each expected Event Log. Needs no
                               implementation.
  run -- <adapter command>     Run every case against an implementation through its
                               adapter (JSON lines on stdin/stdout; see README.md).
  obligations -- <adapter>     Run the four obligation templates against the adapter's
                               bundled plug-ins and oracles.
  coverage [--markdown]        Check that every normative statement is covered by a case
                               or by an entry in coverage.json.

Use: uv run tools/conformance-runner/runner.py self-check
"""
from __future__ import annotations

import argparse
import copy
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC = ROOT / "spec"
CONF = SPEC / "conformance"
CASES = CONF / "cases"

OPEN_REFUSALS = {"invalid-material", "extension-failed", "extension-invalid"}
EARLY_SEARCH_REASONS = {"not-open", "unknown-unit", "not-disclosed", "not-a-search-target", "no-selector"}


def load(path):
    return json.loads(pathlib.Path(path).read_text())


# --------------------------------------------------------------------------- schemas

def make_validator(schema_path):
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    files = list((SPEC / "schemas").glob("*.json")) + [CONF / "case.schema.json"]
    registry = Registry().with_resources(
        (d["$id"], Resource.from_contents(d)) for d in (load(f) for f in files)
    )
    return Draft202012Validator(load(schema_path), registry=registry)


# --------------------------------------------------------------------------- model

class Violation(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Violation(msg)


def near(a, b):
    return abs(a - b) <= 1e-9


class Material:
    """The Material of one Episode, as the checker tracks it."""

    def __init__(self, data):
        self.strata = list(data["strata"]["ids"])
        pairs = {tuple(p) for p in data["strata"]["finer_than"]}
        self.finer = self._closure(pairs)  # (a, b): a is finer than b
        self.budgets = [b["id"] for b in data["budgets"]]
        self.forms = {b["id"]: b["form"] for b in data["budgets"]}
        self.units: dict[str, dict] = {}
        self.order: list[str] = []
        self.parents: dict[str, set[str]] = {}
        self._anc: dict[str, set[str]] | None = None

    @staticmethod
    def _closure(pairs):
        c = set(pairs)
        while True:
            new = {(a, d) for (a, b) in c for (x, d) in c if b == x} - c
            if not new:
                return c
            c |= new

    # --- structural queries
    def anc(self, u):
        if self._anc is None:
            self._anc = {}
            for v in self.units:
                self._anc_of(v, [])
        return self._anc[u]

    def _anc_of(self, u, path):
        if u in self._anc:
            return self._anc[u]
        need(u not in path, f"refines has a cycle through {u}")
        res = set()
        for p in self.parents[u]:
            res.add(p)
            res |= self._anc_of(p, path + [u])
        self._anc[u] = res
        return res

    def covers_of(self, u):
        """The units that u covers: its direct refinements in the covering relation."""
        a = self.anc(u)
        return {p for p in a if not any(p in self.anc(q) for q in a if q != p)}

    def roots(self):
        return [u for u in self.order if not self.parents[u]]

    def coarsest_strata(self):
        return {s for s in self.strata if not any((s, t) in self.finer for t in self.strata if t != s)}

    def cost(self, u, b):
        return self.units[u]["cost"][b]["estimate"]

    # --- validation
    def _check_unit(self, u):
        need(u["stratum"] in self.strata, f"unit {u['id']}: unknown stratum {u['stratum']}")
        for b in self.budgets:
            need(b in u["cost"], f"unit {u['id']}: no cost for budget {b}")
            need(u["cost"][b]["estimate"] >= 0 and u["cost"][b]["tolerance"] >= 0,
                 f"unit {u['id']}: negative cost")
        need(set(u["cost"]) <= set(self.budgets), f"unit {u['id']}: cost for an unknown budget")

    def _check_edge(self, f, c):
        need(f in self.units and c in self.units, f"edge [{f}, {c}]: unknown unit")
        sf, sc = self.units[f]["stratum"], self.units[c]["stratum"]
        need(sf != sc and (sf, sc) in self.finer,
             f"edge [{f}, {c}]: stratum {sf} is not strictly finer than {sc}")

    def load_first(self, data):
        """Validate a first Material (M4.3). Raise Violation if invalid."""
        for (a, b) in self.finer:
            need(a != b and (b, a) not in self.finer, "strata: the order is not a partial order")
        need(self.coarsest_strata(), "strata: no coarsest stratum (M3.2)")
        need(len(self.budgets) == len(set(self.budgets)) and self.budgets, "budgets: none, or ids repeat")
        for u in data["units"]:
            need(u["id"] not in self.units, f"unit id {u['id']} repeats")
            self._check_unit(u)
            self.units[u["id"]] = dict(u)
            self.order.append(u["id"])
            self.parents[u["id"]] = set()
        for f, c in data["edges"]:
            self._check_edge(f, c)
            self.parents[f].add(c)
        self._anc = None
        for u in self.units:
            self.anc(u)
        need(self.roots(), "no root (M3.9)")
        for r in self.roots():
            need(self.units[r]["stratum"] in self.coarsest_strata(),
                 f"root {r} is not at a coarsest stratum (M3.9)")

    def extend(self, units, edges, under):
        """Validate and apply an extension below the units in `under` (M3.12-M3.15)."""
        new = {u["id"] for u in units}
        need(len(new) == len(units), "extension: ids repeat")
        for u in units:
            need(u["id"] not in self.units, f"extension: unit {u['id']} exists already")
        snapshot = (dict(self.units), list(self.order), {k: set(v) for k, v in self.parents.items()})
        try:
            for u in units:
                self._check_unit(u)
                self.units[u["id"]] = dict(u)
                self.order.append(u["id"])
                self.parents[u["id"]] = set()
            for f, c in edges:
                need(f in new, f"extension: edge [{f}, {c}] has an existing finer end (M3.14)")
                self._check_edge(f, c)
                self.parents[f].add(c)
            self._anc = None
            for u in new:
                need(self.parents[u], f"extension: {u} is a new root (M3.14)")
                need(self.anc(u) - new, f"extension: {u} refines no unit that exists (M3.14)")
                need(self.anc(u) & set(under), f"extension: {u} does not refine a unit it extends")
        except Violation:
            self.units, self.order, self.parents = snapshot
            self._anc = None
            raise


class Checker:
    """Follow one case: the expected (or actual) events against the rules."""

    def __init__(self, case):
        self.case = case
        plugins = case.get("plugins", {})
        self.selector = plugins.get("selector", False)
        self.ext_q = {k: list(v) for k, v in plugins.get("extend", {}).items()}
        self.search_q = list(plugins.get("search", []))
        self.limits = case["limits"]
        self.m = Material(case["material"])
        self.disclosed: list[str] = []
        self.withdrawn: set[str] = set()
        self.spent: dict[str, float] = {}
        self.status = None

    # --- helpers
    def _next_ext(self, u):
        q = self.ext_q.get(u)
        need(q, f"no scripted extend reply left for {u}")
        return q.pop(0)

    def available(self):
        d = set(self.disclosed)
        roots = set(self.m.roots())
        return [u for u in self.m.order
                if u not in d and u not in roots and self.m.covers_of(u) & d]

    def targets(self):
        return [u for u in self.disclosed if self.m.units[u]["covers"] == "unbounded"]

    def walls(self):
        return [b for b in self.m.budgets if self.m.forms[b] == "wall"]

    def fits(self, units):
        return all(self.spent[b] + sum(self.m.cost(u, b) for u in units) <= self.limits[b]
                   for b in self.walls())

    def crossed(self, before):
        return [b for b in self.m.budgets if self.m.forms[b] == "gradient"
                and (before[b] > self.limits[b]) != (self.spent[b] > self.limits[b])]

    def stop_status(self):
        avail = self.available()
        if not avail and all(self.m.units[u]["covers"] == "complete" for u in self.disclosed):
            return "complete"
        roots = set(self.m.roots())
        if (not any(self.fits([u]) for u in avail)
                and not [u for u in self.disclosed if u not in roots]
                and not self.targets()):
            return "exhausted"
        return None

    def check_state(self):
        d = set(self.disclosed)
        need(len(d) == len(self.disclosed), "disclosed repeats a unit")
        need(not (d & self.withdrawn), "disclosed and withdrawn overlap (M3.21)")
        need(set(self.m.roots()) <= d, "a root is not disclosed (M3.24)")
        roots = set(self.m.roots())
        for u in d - roots:
            need(self.m.covers_of(u) & d, f"disclosed is not connected at {u} (M3.23)")
        for b in self.m.budgets:
            need(near(self.spent[b], sum(self.m.cost(u, b) for u in d)), f"spent[{b}] is not the sum (M3.25)")
        for u in d:
            need(self.m.units[u]["covers"] != "pending",
                 f"{u} is disclosed with covers = pending: frontier completeness (M3.11)")

    def spent_map(self):
        return {b: self.spent[b] for b in self.m.budgets}

    def _expect_spent(self, ev):
        need(set(ev["spent"]) == set(self.m.budgets), f"{ev['event']}: spent must name every budget")
        for b in self.m.budgets:
            need(near(ev["spent"][b], self.spent[b]), f"{ev['event']}: spent[{b}] is {ev['spent'][b]}, expected {self.spent[b]}")

    # --- entry points
    def run(self, open_result, steps):
        """open_result: the expected (or actual) result of open. steps: list of step dicts,
        each with actual 'events' (for apply) or snapshots."""
        self._open(open_result)
        for n, step in enumerate(steps):
            try:
                if "apply" in step:
                    self._apply(step["apply"], step["events"])
                elif "frontier" in step:
                    self._frontier(step["frontier"])
                elif "state" in step:
                    self._state(step["state"])
            except Violation as e:
                raise Violation(f"step {n + 1}: {e}") from None

    # ----------------------------------------------------------------------- open
    def _open(self, res):
        try:
            self.m.load_first(self.case["material"])
            valid = True
        except Violation as e:
            valid, why = False, str(e)
        if not valid:
            need(res.get("refused") == "invalid-material",
                 f"open: the Material is invalid ({why}), so open must refuse with invalid-material")
            self.status = "refused"
            return
        need(set(self.limits) == set(self.m.budgets), "limits must name every declared budget")
        self.disclosed = self.m.roots()
        self.spent = {b: sum(self.m.cost(r, b) for r in self.disclosed) for b in self.m.budgets}
        pending_roots = [r for r in self.disclosed if self.m.units[r]["covers"] == "pending"]
        reason, exts = self._buffer(pending_roots)
        if reason:
            need(res.get("refused") == reason, f"open: expected refusal {reason}, got {res}")
            self.status = "refused"
            return
        need("events" in res, f"open: expected events, got refusal {res.get('refused')}")
        ev = list(res["events"])
        i = self._commit(exts, ev, 0)
        need(i < len(ev) and ev[i]["event"] == "episode_opened", "open: episode_opened missing or late")
        need(ev[i]["roots"] == self.disclosed, f"episode_opened.roots is {ev[i]['roots']}, expected {self.disclosed}")
        self._expect_spent(ev[i])
        i += 1
        zero = {b: 0 for b in self.m.budgets}
        i = self._crossings(zero, ev, i)
        self.status = "open"
        i = self._stop(ev, i)
        need(i == len(ev), f"open: unexpected event {ev[i] if i < len(ev) else ''}")
        self.check_state()

    # ----------------------------------------------------------------------- extensions
    def _buffer(self, units, extra_units=()):
        """Request and validate the extensions of the pending units in `units`, in order,
        on a scratch copy of the Material. Return (reason, buffered)."""
        scratch = copy.deepcopy(self.m)
        buffered = []
        for u in units:
            if scratch.units[u]["covers"] != "pending":
                continue
            r = self._next_ext(u)
            if "fail" in r:
                return "extension-failed", None
            try:
                scratch.extend(r["units"], r["edges"], [u])
            except Violation:
                return "extension-invalid", None
            buffered.append((u, r))
        return None, buffered

    def _commit(self, buffered, ev, i):
        for u, r in buffered:
            need(i < len(ev) and ev[i]["event"] == "material_extended",
                 f"expected material_extended for {u}, got {ev[i]['event'] if i < len(ev) else 'nothing'}")
            need(_same_units(ev[i]["units"], r["units"]) and _same_edges(ev[i]["edges"], r["edges"]),
                 f"material_extended for {u} does not match the scripted reply")
            self.m.extend(r["units"], r["edges"], [u])
            self.m.units[u]["covers"] = "complete"
            i += 1
        return i

    def _crossings(self, before, ev, i):
        want = self.crossed(before)
        got = []
        while i < len(ev) and ev[i]["event"] == "limit_crossed":
            got.append(ev[i]["budget"])
            need(near(ev[i]["spent"], self.spent[ev[i]["budget"]]), "limit_crossed.spent is wrong")
            i += 1
        need(got == want, f"limit_crossed for {got}, expected {want} (in declared budget order)")
        return i

    def _stop(self, ev, i, closed=False):
        want = "satisfied" if closed else self.stop_status()
        if want:
            need(i < len(ev) and ev[i] == {"event": "episode_stopped", "status": want},
                 f"expected episode_stopped({want})")
            self.status = want
            return i + 1
        need(not (i < len(ev) and ev[i]["event"] == "episode_stopped"),
             f"episode_stopped({ev[i].get('status') if i < len(ev) else ''}) but no stop condition holds")
        return i

    # ----------------------------------------------------------------------- apply
    def _apply(self, d, ev):
        need(self.status != "refused", "a step after a refused open")
        kind = d["kind"]
        reason = None
        if self.status != "open":
            reason = "not-open"
        elif kind == "disclose":
            reason = self._disclose(d, ev)
        elif kind == "withdraw":
            reason = self._withdraw(d, ev)
        elif kind == "search":
            reason = self._search(d, ev)
        elif kind == "close":
            need(ev[:1] == [{"event": "demand_accepted", "demand": d}], "close: demand_accepted first")
            i = self._stop(ev, 1, closed=True)
            need(i == len(ev), "close: unexpected events")
        if reason:
            need(ev == [{"event": "demand_rejected", "demand": d, "reason": reason}],
                 f"expected only demand_rejected({reason}), got {[e['event'] + ('(' + e['reason'] + ')' if 'reason' in e else '') for e in ev]}")
        self.check_state()

    def _dedup(self, ids):
        seen, out = set(), []
        for x in ids:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return out

    def _disclose_body(self, U, ev, i, d, pre_buffered=None):
        """Shared tail of disclose and search-with-disclose, after all checks passed."""
        before = dict(self.spent)
        need(i < len(ev) and ev[i] == {"event": "demand_accepted", "demand": d}, "expected demand_accepted")
        i += 1
        for u in U:
            need(i < len(ev) and ev[i]["event"] == "unit_disclosed" and ev[i]["unit"] == u,
                 f"expected unit_disclosed({u})")
            self.withdrawn.discard(u)
            self.disclosed.append(u)
            for b in self.m.budgets:
                self.spent[b] += self.m.cost(u, b)
            self._expect_spent(ev[i])
            i += 1
        i = self._crossings(before, ev, i)
        i = self._stop(ev, i)
        need(i == len(ev), f"unexpected event {ev[i] if i < len(ev) else ''}")

    def _disclose(self, d, ev):
        U = self._dedup(d["units"])
        avail = set(self.available())
        for u in U:
            if u not in self.m.units:
                return "unknown-unit"
            if u not in avail:
                return "not-available"
        if not self.fits(U):
            return "wall"
        reason, buffered = self._buffer(U)
        if reason:
            return reason
        i = self._commit(buffered, ev, 0)
        self._disclose_body(U, ev, i, d)
        return None

    def _withdraw(self, d, ev):
        U = self._dedup(d["units"])
        roots = set(self.m.roots())
        for u in U:
            if u not in self.disclosed:
                return "not-disclosed"
            if u in roots:
                return "root"
        W = set(U)
        while True:
            more = {w for w in self.disclosed if w not in W and w not in roots
                    and not (self.m.covers_of(w) & (set(self.disclosed) - W))}
            if not more:
                break
            W |= more
        W = [w for w in self.disclosed if w in W]
        W.sort(key=lambda w: self.disclosed.index(w), reverse=True)
        before = dict(self.spent)
        need(ev[:1] == [{"event": "demand_accepted", "demand": d}], "withdraw: demand_accepted first")
        i = 1
        for w in W:
            need(i < len(ev) and ev[i]["event"] == "unit_withdrawn" and ev[i]["unit"] == w,
                 f"expected unit_withdrawn({w}) (cascade, most recently disclosed first)")
            self.disclosed.remove(w)
            self.withdrawn.add(w)
            for b in self.m.budgets:
                self.spent[b] -= self.m.cost(w, b)
            self._expect_spent(ev[i])
            i += 1
        i = self._crossings(before, ev, i)
        i = self._stop(ev, i)
        need(i == len(ev), f"withdraw: unexpected event {ev[i] if i < len(ev) else ''}")
        return None

    def _search(self, d, ev):
        t = d["target"]
        if t not in self.m.units:
            return "unknown-unit"
        if t not in self.disclosed:
            return "not-disclosed"
        if self.m.units[t]["covers"] != "unbounded":
            return "not-a-search-target"
        if not self.selector:
            return "no-selector"
        need(self.search_q, "no scripted search reply left")
        r = self.search_q.pop(0)
        if "fail" in r:
            return "search-failed"
        if len(r["hits"]) > d["count"]:
            return "too-many-hits"
        H = [h for h in r["hits"] if h["id"] not in self.m.units]
        hid = {h["id"] for h in H}
        E = [e for e in r["edges"] if e[0] in hid]
        scratch = copy.deepcopy(self.m)
        try:
            scratch.extend(H, E, [t])
        except Violation:
            return "search-invalid"
        U2 = []
        if d.get("disclose", False):
            saved = self.m
            self.m = scratch
            avail = set(self.available())
            U2 = [h["id"] for h in r["hits"] if h["id"] in avail]
            U2 = self._dedup(U2)
            if not self.fits(U2):
                self.m = saved
                return "wall"
            reason, buffered = self._buffer(U2)
            self.m = saved
            if reason:
                return reason
        need(ev[:1] and ev[0]["event"] == "material_extended", "search: material_extended(H) first")
        need(_same_units(ev[0]["units"], H) and _same_edges(ev[0]["edges"], E),
             "search: material_extended does not match the new hits and their edges")
        self.m.extend(H, E, [t])
        i = 1
        if d.get("disclose", False):
            i = self._commit(buffered, ev, i)
            self._disclose_body(U2, ev, i, d)
        else:
            need(i < len(ev) and ev[i] == {"event": "demand_accepted", "demand": d}, "search: demand_accepted")
            i = self._stop(ev, i + 1)
            need(i == len(ev), f"search: unexpected event {ev[i] if i < len(ev) else ''}")
        return None

    # ----------------------------------------------------------------------- snapshots
    def frontier(self):
        return {
            "available": [{"id": u, "scent": self.m.units[u]["scent"], "stratum": self.m.units[u]["stratum"],
                           "cost": self.m.units[u]["cost"]} for u in self.available()],
            "search_targets": [{"id": u, "scent": self.m.units[u]["scent"]} for u in self.targets()],
            "budgets": {b: {"spent": self.spent[b], "limit": self.limits[b], "form": self.m.forms[b],
                            "headroom": self.limits[b] - self.spent[b]} for b in self.m.budgets},
        }

    def state(self):
        return {"disclosed": list(self.disclosed), "withdrawn": sorted(self.withdrawn), "status": self.status}

    def _frontier(self, want):
        got = self.frontier()
        need(_same_frontier(got, want), f"frontier differs:\n  expected {json.dumps(want)}\n  computed {json.dumps(got)}")

    def _state(self, want):
        got = self.state()
        need(want["disclosed"] == got["disclosed"] and sorted(want["withdrawn"]) == got["withdrawn"]
             and want["status"] == got["status"],
             f"state differs:\n  expected {json.dumps(want)}\n  computed {json.dumps(got)}")


# --------------------------------------------------------------------------- comparison

def _canon(x):
    return json.dumps(x, sort_keys=True)


def _same_units(a, b):
    return sorted(map(_canon, a)) == sorted(map(_canon, b))


def _same_edges(a, b):
    return sorted(map(tuple, a)) == sorted(map(tuple, b))


def _same_frontier(a, b):
    """M3.30: the Frontier is a set; its order is not specified."""
    return (sorted(map(_canon, a["available"])) == sorted(map(_canon, b["available"]))
            and sorted(map(_canon, a["search_targets"])) == sorted(map(_canon, b["search_targets"]))
            and _canon(a["budgets"]) == _canon(b["budgets"]))


def _same_events(a, b):
    """M9.1: the Event Log is exact. Numbers compare with a small tolerance."""
    return _canon(_round(a)) == _canon(_round(b))


def _round(x):
    if isinstance(x, float):
        return round(x, 9)
    if isinstance(x, list):
        return [_round(v) for v in x]
    if isinstance(x, dict):
        return {k: _round(v) for k, v in x.items()}
    return x


# --------------------------------------------------------------------------- modes

def case_files(only=None):
    files = sorted(CASES.glob("*.json"))
    if only:
        files = [f for f in files if f.stem in only]
    return files


def self_check(args):
    v = make_validator(CONF / "case.schema.json")
    bad = 0
    ids = set()
    for f in case_files(args.cases):
        case = load(f)
        errs = sorted(v.iter_errors(case), key=lambda e: list(e.path))
        problems = [f"schema: {'/'.join(map(str, e.path))}: {e.message[:160]}" for e in errs]
        if not errs:
            if case["id"] != f.stem:
                problems.append(f"id {case['id']} does not match the file name")
            if case["id"] in ids:
                problems.append("id repeats")
            ids.add(case["id"])
            try:
                Checker(case).run(case["open"], case["steps"])
            except Violation as e:
                problems.append(f"checker: {e}")
        if problems:
            bad += 1
            print(f"FAIL {f.stem}")
            for p in problems:
                print(f"     {p}")
        elif args.verbose:
            print(f"ok   {f.stem}")
    total = len(case_files(args.cases))
    print(f"\nself-check: {total - bad} of {total} cases consistent")
    return 1 if bad else 0


class Adapter:
    def __init__(self, cmd):
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)

    def ask(self, msg):
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(f"adapter closed its output after {msg['cmd']}")
        return json.loads(line)

    def close(self):
        try:
            self.ask({"cmd": "bye"})
        except Exception:
            pass
        try:
            self.p.stdin.close()
        except Exception:
            pass
        self.p.terminate()


def check_declaration(decl):
    v = make_validator(SPEC / "schemas" / "declaration.schema.json")
    errs = [e.message for e in v.iter_errors(decl)]
    names = decl.get("names", {})
    if len(set(names.values())) != len(names):
        errs.append("names: the mapping is not one-to-one (M8.3)")
    manifest_major = decl.get("manifest_version", "0").split(".")[0]
    impl_major = decl.get("implementation", {}).get("version", "0").split(".")[0]
    if manifest_major != impl_major:
        errs.append(f"major versions differ: manifest {manifest_major}, implementation {impl_major} (M8.5)")
    return errs


def run(args):
    ad = Adapter(args.adapter)
    passed = failed = 0
    try:
        hello = ad.ask({"cmd": "hello"})
        errs = check_declaration(hello.get("declaration", {}))
        if errs:
            print("declaration: FAIL")
            for e in errs:
                print(f"     {e}")
        else:
            print("declaration: ok")
        for f in case_files(args.cases):
            case = load(f)
            try:
                problems = run_case(ad, case)
            except (RuntimeError, json.JSONDecodeError, BrokenPipeError) as e:
                failed += 1
                print(f"FAIL {case['id']}\n     the adapter stopped: {e}")
                break
            if problems:
                failed += 1
                print(f"FAIL {case['id']}")
                for p in problems[:5]:
                    print(f"     {p}")
            else:
                passed += 1
                if args.verbose:
                    print(f"ok   {case['id']}")
    finally:
        ad.close()
    print(f"\nrun: {passed} passed, {failed} failed")
    return 1 if failed or errs else 0


def run_case(ad, case):
    problems = []
    r = ad.ask({"cmd": "load", "case_id": case["id"], "material": case["material"],
                "limits": case["limits"], "plugins": case.get("plugins", {})})
    if not r.get("ok"):
        return [f"load: {r}"]
    got_open = ad.ask({"cmd": "open"})
    want_open = case["open"]
    if "refused" in want_open:
        if got_open.get("refused") != want_open["refused"]:
            problems.append(f"open: expected refusal {want_open['refused']}, got {got_open}")
        return problems
    if not _same_events(got_open.get("events"), want_open["events"]):
        problems.append(f"open: events differ\n       expected {_canon(want_open['events'])}\n       got      {_canon(got_open.get('events'))}")
        return problems
    actual_steps = []
    for n, step in enumerate(case["steps"], 1):
        if "apply" in step:
            got = ad.ask({"cmd": "apply", "demand": step["apply"]}).get("events")
            actual_steps.append({"apply": step["apply"], "events": got})
            if not _same_events(got, step["events"]):
                problems.append(f"step {n}: events differ\n       expected {_canon(step['events'])}\n       got      {_canon(got)}")
                break
        elif "frontier" in step:
            got = ad.ask({"cmd": "frontier"})
            if not _same_frontier(got, step["frontier"]):
                problems.append(f"step {n}: frontier differs\n       expected {_canon(step['frontier'])}\n       got      {_canon(got)}")
        elif "state" in step:
            got = ad.ask({"cmd": "state"})
            if not (got.get("disclosed") == step["state"]["disclosed"]
                    and sorted(got.get("withdrawn", [])) == sorted(step["state"]["withdrawn"])
                    and got.get("status") == step["state"]["status"]):
                problems.append(f"step {n}: state differs: expected {_canon(step['state'])}, got {_canon(got)}")
    if not problems:
        try:
            Checker(case).run(got_open, actual_steps)
        except Violation as e:
            problems.append(f"invariant checker: {e}")
    return problems


# --------------------------------------------------------------------------- obligations

def obligations(args):
    ad = Adapter(args.adapter)
    results = {}
    try:
        built = ad.ask({"cmd": "ob.build"})
        if built.get("unsupported"):
            print("obligations: the adapter has no bundled Material Provider (ob.build unsupported)")
            return 0
        m = Material(built["material"])
        m.load_first(built["material"])
        depth = args.depth
        frontier = [u for u in m.order if m.units[u]["covers"] == "pending"]
        extended = []
        while frontier and depth > 0:
            nxt = []
            for u in frontier:
                r = ad.ask({"cmd": "ob.extend", "id": u})
                if "fail" in r:
                    continue
                m.extend(r["units"], r["edges"], [u])
                m.units[u]["covers"] = "complete"
                extended.append(u)
                nxt += [x["id"] for x in r["units"] if x["covers"] == "pending"]
            frontier, depth = nxt, depth - 1

        def oracle(name, **kw):
            return ad.ask({"cmd": "ob.oracle", "name": name, "args": kw})

        def payload(u):
            return ad.ask({"cmd": "ob.payload", "id": u}).get("payload")

        # O-2 true coarsening
        r = oracle("contradicts", coarse=None, fine=None, probe=True)
        if r.get("unsupported"):
            results["O-2"] = "not-tested"
        else:
            bad = [(f, c) for f in m.units for c in m.anc(f)
                   if oracle("contradicts", coarse=payload(c), fine=payload(f)).get("result")]
            results["O-2"] = "fail" if bad else "pass"
        # O-3 cost honesty
        r = oracle("measure", payload=None, budget=None, probe=True)
        if r.get("unsupported"):
            results["O-3"] = "not-tested"
        else:
            bad = []
            for u in m.units:
                p = payload(u)
                for b in m.budgets:
                    q = oracle("measure", payload=p, budget=b).get("result")
                    c = m.units[u]["cost"][b]
                    if abs(q - c["estimate"]) > c["tolerance"]:
                        bad.append((u, b, q))
            results["O-3"] = "fail" if bad else "pass"
        # O-4 frontier completeness
        r = oracle("all_covers", id=None, probe=True)
        if r.get("unsupported"):
            results["O-4"] = "not-tested"
        else:
            bad = [u for u in extended
                   if set(oracle("all_covers", id=u).get("result", [])) != {x for x in m.units if u in m.covers_of(x)}]
            results["O-4"] = "fail" if bad else "pass"
        # O-1 coherence: the down-set that one unit generates, a connected State
        r = oracle("usable", disclosed=None, probe=True)
        if r.get("unsupported"):
            results["O-1"] = "not-tested"
        else:
            bad = []
            for u in m.units:
                ds = sorted({u} | m.anc(u) | set(m.roots()))
                if not oracle("usable", disclosed=ds).get("result"):
                    bad.append(u)
            results["O-1"] = "fail" if bad else "pass"
    finally:
        ad.close()
    for k in ("O-1", "O-2", "O-3", "O-4"):
        print(f"{k}: {results.get(k, 'not-tested')}")
    return 1 if "fail" in results.values() else 0


def coverage(args):
    """Every normative statement must be covered by a case, or by an entry in coverage.json."""
    import re
    ids = re.findall(r"\*\*\[(M\d+\.\d+)\]\*\*", (SPEC / "manifest.md").read_text())
    by_case = {}
    for f in case_files():
        for x in load(f)["covers"]:
            by_case.setdefault(x, []).append(f.stem)
    other = {k: v for k, v in load(CONF / "coverage.json").items() if not k.startswith("$")}
    missing = [i for i in ids if i not in by_case and i not in other]
    unknown = sorted((set(by_case) | set(other)) - set(ids))
    rows = []
    for i in ids:
        if i in by_case:
            rows.append((i, "case", ", ".join(by_case[i])))
        elif i in other:
            rows.append((i, other[i]["by"], other[i]["why"]))
    if args.markdown:
        print("| Statement | Covered by | Where, or why |\n|---|---|---|")
        for i, by, where in rows:
            print(f"| {i} | {by} | {where} |")
    counts = {}
    for _, by, _ in rows:
        counts[by] = counts.get(by, 0) + 1
    print(f"\ncoverage: {len(ids)} statements; " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())),
          file=sys.stderr)
    for i in missing:
        print(f"UNCOVERED {i}", file=sys.stderr)
    for i in unknown:
        print(f"UNKNOWN STATEMENT {i}", file=sys.stderr)
    return 1 if missing or unknown else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("self-check")
    s.add_argument("cases", nargs="*")
    s.add_argument("-v", "--verbose", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--cases", nargs="*")
    r.add_argument("-v", "--verbose", action="store_true")
    r.add_argument("adapter", nargs=argparse.REMAINDER)
    c = sub.add_parser("coverage")
    c.add_argument("--markdown", action="store_true")
    o = sub.add_parser("obligations")
    o.add_argument("--depth", type=int, default=3)
    o.add_argument("adapter", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    if getattr(args, "adapter", None) and args.adapter[:1] == ["--"]:
        args.adapter = args.adapter[1:]
    sys.exit({"self-check": self_check, "run": run, "obligations": obligations, "coverage": coverage}[args.mode](args))


if __name__ == "__main__":
    main()
