"""Verify runnable examples stay working and satisfy the manifest's invariant checker."""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import progressive_disclosure as pd

ROOT = pathlib.Path(__file__).resolve().parents[3]
DEMO = ROOT / "impl" / "python" / "examples" / "agent_skills_demo.py"


def _load_demo() -> object:
    spec = importlib.util.spec_from_file_location("agent_skills_demo", DEMO)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_agent_skills_demo_runs_and_enforces_wall_and_eviction() -> None:
    mod = _load_demo()
    ep: pd.Episode = mod.run_demo(verbose=False)  # type: ignore[attr-defined]
    assert ep.status == "satisfied"
    assert "incident-triage/body" in ep.state.withdrawn
    assert "sql-query/body" in ep.state.disclosed
    assert any(isinstance(e, pd.DemandRejected) and e.reason == "wall" for e in ep.events)
    assert ep.frontier().budgets["tokens"].spent <= 150.0
