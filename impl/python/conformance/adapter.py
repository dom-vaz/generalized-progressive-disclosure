"""The conformance adapter for the Python implementation (spec/conformance/README.md Section 4).

    uv run tools/conformance-runner/runner.py run -- python impl/python/conformance/adapter.py
    ... run -- python impl/python/conformance/adapter.py --async

With --async, every case runs through AsyncEpisode instead of Episode. The obligation
commands (ob.*) use the Markdown plug-in set on the sample document that it bundles.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import progressive_disclosure as pd
from progressive_disclosure import codec
from progressive_disclosure_markdown import MarkdownProvider, sample_document

ASYNC = "--async" in sys.argv[1:]


class ScriptedProvider:
    def __init__(self, replies: dict[str, list[Any]]) -> None:
        self.replies = {k: list(v) for k, v in replies.items()}

    def extend(self, unit: pd.Unit) -> pd.Extension:
        queue = self.replies.get(unit.id)
        if not queue:
            raise LookupError(f"the case scripts no reply for extend({unit.id})")
        r = queue.pop(0)
        if r.get("fail"):
            raise RuntimeError("scripted failure")
        return pd.Extension(
            tuple(codec.unit_from_json(u) for u in r["units"]), tuple((f, c) for f, c in r["edges"])
        )


class ScriptedSelector:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)

    def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:
        if not self.replies:
            raise LookupError("the case scripts no reply for search")
        r = self.replies.pop(0)
        if r.get("fail"):
            raise RuntimeError("scripted failure")
        return pd.SearchResult(
            tuple(codec.unit_from_json(u) for u in r["hits"]), tuple((f, c) for f, c in r["edges"])
        )


class AsyncScriptedProvider(ScriptedProvider):
    async def extend(self, unit: pd.Unit) -> pd.Extension:  # type: ignore[override]
        await asyncio.sleep(0)
        return ScriptedProvider.extend(self, unit)


class AsyncScriptedSelector(ScriptedSelector):
    async def search(self, target: pd.Unit, query: object, count: int) -> pd.SearchResult:  # type: ignore[override]
        await asyncio.sleep(0)
        return ScriptedSelector.search(self, target, query, count)


def declaration() -> dict[str, Any]:
    names = [
        "Unit",
        "Stratum",
        "Material",
        "refines",
        "Budget",
        "Demand",
        "State",
        "Episode",
        "Frontier",
        "Selector",
    ]
    md_plugin = "progressive-disclosure-markdown"
    ret_plugin = "progressive-disclosure-retrieval"
    ts_plugin = "progressive-disclosure-timeseries"
    return {
        "manifest_version": pd.MANIFEST_VERSION,
        "implementation": {
            "name": "progressive-disclosure",
            "version": pd.__version__,
            "language": "python",
        },
        "names": {n: n for n in names},
        "obligations": [
            {
                "plugin": md_plugin,
                "obligation": "O-1",
                "claimed": True,
                "oracle": "none; headings and paragraphs are kept whole",
                "result": "not-tested",
            },
            {
                "plugin": md_plugin,
                "obligation": "O-2",
                "claimed": True,
                "oracle": "none; a section's lead paragraph is copied from its text",
                "result": "not-tested",
            },
            {
                "plugin": md_plugin,
                "obligation": "O-3",
                "claimed": True,
                "oracle": "word count",
                "result": "pass",
            },
            {
                "plugin": md_plugin,
                "obligation": "O-4",
                "claimed": True,
                "oracle": "the parsed heading tree",
                "result": "pass",
            },
            {
                "plugin": ret_plugin,
                "obligation": "O-1",
                "claimed": True,
                "oracle": "none; delegates document sections to progressive-disclosure-markdown",
                "result": "not-tested",
            },
            {
                "plugin": ret_plugin,
                "obligation": "O-2",
                "claimed": True,
                "oracle": "none; delegates document sections to progressive-disclosure-markdown",
                "result": "not-tested",
            },
            {
                "plugin": ret_plugin,
                "obligation": "O-3",
                "claimed": True,
                "oracle": "word count across corpus documents",
                "result": "pass",
            },
            {
                "plugin": ret_plugin,
                "obligation": "O-4",
                "claimed": True,
                "oracle": "per-document parsed heading tree",
                "result": "pass",
            },
            {
                "plugin": ts_plugin,
                "obligation": "O-1",
                "claimed": True,
                "oracle": "none; bucket aggregates partition contiguous intervals",
                "result": "not-tested",
            },
            {
                "plugin": ts_plugin,
                "obligation": "O-2",
                "claimed": True,
                "oracle": "numeric interval and min/max range check (contradicts)",
                "result": "pass",
            },
            {
                "plugin": ts_plugin,
                "obligation": "O-3",
                "claimed": True,
                "oracle": "1 row per aggregate bucket",
                "result": "pass",
            },
            {
                "plugin": ts_plugin,
                "obligation": "O-4",
                "claimed": True,
                "oracle": "bucket subdivision tree",
                "result": "pass",
            },
        ],
        "suite_result": {"suite_version": "1.0.0", "passed": 0, "failed": 0},
    }


class Session:
    def __init__(self) -> None:
        self.episode: pd.Episode | pd.AsyncEpisode | None = None
        self.case: dict[str, Any] = {}
        self.md = MarkdownProvider(sample_document(), name="sample")

    def handle(self, msg: dict[str, Any]) -> Any:
        cmd = msg["cmd"]
        if cmd == "hello":
            return {"declaration": declaration()}
        if cmd == "load":
            self.case, self.episode = msg, None
            return {"ok": True}
        if cmd == "open":
            return self._open()
        if cmd == "apply":
            assert self.episode is not None
            demand = codec.demand_from_json(msg["demand"])
            if isinstance(self.episode, pd.AsyncEpisode):
                events = asyncio.run(self.episode.apply(demand))
            else:
                events = self.episode.apply(demand)
            return {"events": [codec.event_to_json(e) for e in events]}
        if cmd == "frontier":
            assert self.episode is not None
            return codec.frontier_to_json(self.episode.frontier())
        if cmd == "state":
            assert self.episode is not None
            return codec.state_to_json(self.episode.state)
        if cmd == "ob.build":
            return {"material": codec.material_to_json(self.md.build())}
        if cmd == "ob.extend":
            try:
                ext = self.md.extend(self.md.unit(msg["id"]))
            except Exception:
                return {"fail": True}
            return {
                "units": [codec.unit_to_json(u) for u in ext.units],
                "edges": [list(e) for e in ext.edges],
            }
        if cmd == "ob.payload":
            return {"payload": self.md.payload(msg["id"])}
        if cmd == "ob.oracle":
            return self._oracle(msg["name"], msg.get("args", {}))
        return {"error": f"unknown command {cmd}"}

    def _open(self) -> Any:
        material = codec.material_from_json(self.case["material"])
        plugins = self.case.get("plugins", {})
        try:
            if ASYNC:
                self.episode = asyncio.run(
                    pd.AsyncEpisode.open(
                        material,
                        self.case["limits"],
                        provider=AsyncScriptedProvider(plugins.get("extend", {})),
                        selector=AsyncScriptedSelector(plugins.get("search", []))
                        if plugins.get("selector")
                        else None,
                    )
                )
            else:
                self.episode = pd.Episode.open(
                    material,
                    self.case["limits"],
                    provider=ScriptedProvider(plugins.get("extend", {})),
                    selector=ScriptedSelector(plugins.get("search", []))
                    if plugins.get("selector")
                    else None,
                )
        except pd.OpenRefused as refused:
            return {"refused": refused.reason}
        return {"events": [codec.event_to_json(e) for e in self.episode.events]}

    def _oracle(self, name: str, args: dict[str, Any]) -> Any:
        if name == "measure":
            if args.get("probe"):
                return {"result": None}
            return {"result": len(str(args["payload"]).split())}
        if name == "all_covers":
            if args.get("probe"):
                return {"result": None}
            return {"result": self.md.all_covers(args["id"])}
        return {"unsupported": True}


def main() -> None:
    session = Session()
    for line in sys.stdin:
        msg = json.loads(line)
        if msg["cmd"] == "bye":
            print(json.dumps({"ok": True}), flush=True)
            return
        print(json.dumps(session.handle(msg)), flush=True)


if __name__ == "__main__":
    main()
