#!/usr/bin/env python3
"""A test double for the runner: an adapter that plays back each case's expected answers.

It has no engine. It exists so that the runner's `run` mode and the adapter protocol can be
tested before any implementation exists. With REPLAY_BREAK=1 it corrupts one event, which
the runner must report.
"""
import json
import os
import pathlib
import sys

CASES = pathlib.Path(__file__).resolve().parents[2] / "spec" / "conformance" / "cases"
BREAK = os.environ.get("REPLAY_BREAK") == "1"

DECLARATION = {
    "manifest_version": "1.0.0",
    "implementation": {"name": "replay-adapter", "version": "1.0.0", "language": "none"},
    "names": {n: n for n in ["Unit", "Stratum", "Material", "refines", "Budget", "Demand",
                             "State", "Episode", "Frontier", "Selector"]},
    "obligations": [],
    "suite_result": {"suite_version": "1.0.0", "passed": 0, "failed": 0},
}


def main():
    case, steps = None, []
    for line in sys.stdin:
        msg = json.loads(line)
        cmd = msg["cmd"]
        if cmd == "hello":
            out = {"declaration": DECLARATION}
        elif cmd == "load":
            case = json.loads((CASES / f"{msg['case_id']}.json").read_text())
            steps = list(case["steps"])
            out = {"ok": True}
        elif cmd == "open":
            out = json.loads(json.dumps(case["open"]))
            if BREAK and "events" in out:
                for e in out["events"]:
                    if e["event"] == "episode_opened":
                        for k in e["spent"]:
                            e["spent"][k] += 1
        elif cmd == "apply":
            while steps and "apply" not in steps[0]:
                steps.pop(0)
            out = {"events": steps.pop(0)["events"]}
        elif cmd in ("frontier", "state"):
            while steps and cmd not in steps[0]:
                steps.pop(0)
            out = steps.pop(0)[cmd]
        elif cmd.startswith("ob."):
            out = {"unsupported": True}
        elif cmd == "bye":
            print(json.dumps({"ok": True}), flush=True)
            return
        else:
            out = {"error": f"unknown command {cmd}"}
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
