"""Runnable demo: an AI agent loading skills under a hard token wall.

Run from the repository root:
    uv run --project impl/python impl/python/examples/agent_skills_demo.py

This demonstrates the full Generalized Progressive Disclosure lifecycle on an unchanged core:
  1. Coarse index roots open cheaply (name + 1-line description per skill).
  2. The Frontier shows available next strata with scent and token cost before spending.
  3. Lazy extension (`covers="pending"`) loads deeper strata only when demanded.
  4. An atomic `wall` rejection stops a batch that would exceed the context budget.
  5. Explicit `Withdraw` evicts a heavy skill body to reclaim tokens (never silent).
  6. Exact `Episode.replay` reconstructs the final state from the Event Log alone.
"""

from __future__ import annotations

from dataclasses import dataclass

from progressive_disclosure import (
    BudgetDeclaration,
    Close,
    Cost,
    DemandRejected,
    Disclose,
    Episode,
    Extension,
    Material,
    Strata,
    Unit,
    UnitId,
    Withdraw,
)

STRATA = Strata.chain("index", "summary", "body", "reference")
BUDGET = BudgetDeclaration("tokens", "tokens", "wall")


@dataclass(frozen=True)
class Skill:
    id: str
    index: str
    summary: str
    body: str
    reference: str


SKILLS: tuple[Skill, ...] = (
    Skill(
        id="incident-triage",
        index="incident-triage: Diagnose production outages and coordinate mitigations.",
        summary=(
            "Check active alerts, isolate blast radius, verify recent deploys, and open an "
            "incident channel before running rollback steps."
        ),
        body=(
            "Step 1: Query error rates by service and region over the last 15 minutes. "
            "Step 2: Compare timestamps against the deployment log to spot canary regressions. "
            "Step 3: Capture failing request IDs and stack traces before restarting pods. "
            "Step 4: If error budget burn exceeds 5x baseline for 5 minutes, trigger automated "
            "rollback and post a status update with owner, impact, and next check-in time. "
            "Step 5: Preserve logs and metrics snapshots for the post-incident review."
        ),
        reference=(
            "Escalation matrix: Sev-1 pages on-call SRE and VP Engineering within 5 minutes; "
            "Sev-2 pages service owner within 15 minutes. Rollback command requires change-ticket "
            "reference and green health-check verification on two consecutive probes."
        ),
    ),
    Skill(
        id="sql-query",
        index="sql-query: Run read-only analytical queries against the metrics warehouse.",
        summary=(
            "Use the read-only replica, bound every query with a time window and LIMIT, and "
            "avoid SELECT * on high-cardinality event tables."
        ),
        body=(
            "Connect using the analytics_ro role with a 15-second statement timeout. Always filter "
            "by partition key (event_date) before joining dimension tables. Prefer approximate "
            "aggregations for exploratory counts over 10 million rows and export full result sets "
            "only after verifying row estimates with EXPLAIN."
        ),
        reference=(
            "Primary tables: events_hourly (partitioned by event_date), service_slo_daily, "
            "deploy_audit. Retention is 90 days hot storage and 2 years cold Parquet archive."
        ),
    ),
    Skill(
        id="deploy-release",
        index="deploy-release: Promote a verified build from staging to production.",
        summary=(
            "Verify green CI, confirm zero open Sev-1 incidents, roll out to 5% canary traffic, "
            "and watch latency and error gates before full promotion."
        ),
        body=(
            "Confirm artifact digest matches staging SHA. Run canary at 5% traffic for 10 minutes, "
            "then 25% for 10 minutes, then 100%. Abort immediately if p99 latency increases by "
            "more than 20% or 5xx rate exceeds 0.5%. Record the release tag in the changelog."
        ),
        reference=(
            "Production freeze windows: Fridays after 15:00 UTC and during quarterly billing runs. "
            "Emergency overrides require two staff engineer approvals."
        ),
    ),
    Skill(
        id="cost-audit",
        index="cost-audit: Inspect cloud spend anomalies and idle compute resources.",
        summary=(
            "Group daily spend by team and service tag, flag >20% week-over-week spikes, and "
            "list unattached volumes or idle GPU nodes."
        ),
        body=(
            "Pull the last 14 days of normalized billing rows, filter out committed-use renewals, "
            "and rank services by absolute dollar delta. Cross-reference spikes with autoscaler "
            "events and report top three actionable savings opportunities."
        ),
        reference=(
            "Tag policy requires owner, env, and cost_center on every workload. Untagged resources "
            "are flagged in the weekly FinOps digest."
        ),
    ),
)


def estimate_tokens(text: str) -> int:
    """Simple deterministic token estimate (1 word ≈ 1 token for this self-contained demo)."""
    return len(text.split())


class SkillProvider:
    """Material Provider and Payload Source for a catalog of agent skills.

    Each skill grows lazily along index -> summary -> body -> reference.
    """

    def __init__(self, skills: tuple[Skill, ...]) -> None:
        self._skills = {s.id: s for s in skills}
        self._payloads: dict[UnitId, str] = {}

    def build(self) -> Material:
        roots = []
        for s in self._skills.values():
            uid = f"{s.id}/index"
            self._payloads[uid] = s.index
            roots.append(
                Unit(
                    id=uid,
                    stratum="index",
                    scent=s.index,
                    cost={"tokens": Cost(estimate_tokens(s.index))},
                    covers="pending",
                    payload=s.index,
                )
            )
        return Material(STRATA, (BUDGET,), tuple(roots))

    def extend(self, unit: Unit) -> Extension:
        skill_id, level = unit.id.split("/", 1)
        skill = self._skills[skill_id]
        next_level = {"index": "summary", "summary": "body", "body": "reference"}.get(level)
        if next_level is None:
            return Extension()
        text = getattr(skill, next_level)
        child_id = f"{skill_id}/{next_level}"
        self._payloads[child_id] = text
        child = Unit(
            id=child_id,
            stratum=next_level,
            scent=f"{skill_id} ({next_level}, ~{estimate_tokens(text)} tokens)",
            cost={"tokens": Cost(estimate_tokens(text))},
            covers="complete" if next_level == "reference" else "pending",
            payload=text,
        )
        return Extension((child,), ((child.id, unit.id),))

    def payload(self, unit: UnitId) -> str:
        return self._payloads[unit]


def run_demo(*, verbose: bool = True) -> Episode:
    """Run a realistic agent episode under a tight 150-token wall."""
    provider = SkillProvider(SKILLS)
    first_material = provider.build()
    limits = {"tokens": 150.0}
    ep = Episode.open(first_material, limits, provider=provider)

    def show(title: str) -> None:
        if not verbose:
            return
        b = ep.frontier().budgets["tokens"]
        print(f"\n=== {title} ===")
        print(f"Budget: {b.spent:.0f}/{b.limit:.0f} tokens (headroom: {b.headroom:.0f})")
        print("Frontier:")
        for u in sorted(ep.frontier().available, key=lambda x: x.id):
            print(f"  - {u.id:<26} cost={u.cost['tokens'].estimate:>3.0f}  scent={u.scent}")

    show("1. Episode opened (4 skill index roots disclosed)")

    # Agent sees an outage question -> loads incident-triage summary, then full body.
    ep.apply(Disclose(("incident-triage/summary",)))
    ep.apply(Disclose(("incident-triage/body",)))
    show("2. Loaded incident-triage summary + full body")

    # Agent now wants both sql-query and deploy-release summaries at once -> hits the wall!
    rejected = ep.apply(Disclose(("sql-query/summary", "deploy-release/summary")))
    assert isinstance(rejected[0], DemandRejected) and rejected[0].reason == "wall"
    if verbose:
        print(f"\n=== 3. Batch demand rejected atomically: {rejected[0].reason!r} ===")
        print("State unchanged — neither skill summary was partially loaded.")

    # Agent explicitly evicts the heavy incident-triage body to reclaim budget.
    ep.apply(Withdraw(("incident-triage/body",)))
    show("4. Withdrew incident-triage/body (explicit eviction, tokens reclaimed)")

    # Now sql-query/summary + sql-query/body fit comfortably under the wall.
    ep.apply(Disclose(("sql-query/summary",)))
    ep.apply(Disclose(("sql-query/body",)))
    show("5. Loaded sql-query summary + body within budget")

    # Task complete -> close episode and verify exact replay from the Event Log.
    ep.apply(Close())
    rebuilt = Episode.replay(first_material, limits, ep.events)
    assert rebuilt.state == ep.state
    assert rebuilt.demands == ep.demands

    if verbose:
        print(f"\n=== 6. Closed ({ep.status}) and verified exact Event Log replay ===")
        print(f"Disclosed ({len(ep.state.disclosed)}): {list(ep.state.disclosed)}")
        print(f"Withdrawn ({len(ep.state.withdrawn)}): {sorted(ep.state.withdrawn)}")
        print(f"Total events logged: {len(ep.events)}")

    return ep


if __name__ == "__main__":
    run_demo(verbose=True)
