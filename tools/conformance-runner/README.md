# Conformance Runner

A black-box runner for the [Generalized Progressive Disclosure conformance suite](../../spec/conformance/). The suite and manifest are normative; wherever this tool disagrees with `spec/`, the runner has a bug.

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/) (automatically installs `jsonschema` on first run).

| Command | Purpose |
|---|---|
| `uv run tools/conformance-runner/runner.py self-check` | Validates all 42 cases against `case.schema.json` and runs the invariant checker on expected Event Logs. |
| `uv run tools/conformance-runner/runner.py coverage` | Verifies every normative statement `[M*.*]` is covered (`--markdown` prints a full table). |
| `uv run tools/conformance-runner/runner.py run -- <adapter cmd>` | Executes all 42 conformance cases against any implementation via the stdio JSON-lines adapter protocol. |
| `uv run tools/conformance-runner/runner.py obligations -- <adapter cmd>` | Runs the four obligation test templates (`O-1`–`O-4`) against bundled plugins and oracles. |

`replay_adapter.py` is a reference test double that replays expected answers (or corrupts events when `REPLAY_BREAK=1`) to verify the runner itself:

```bash
uv run tools/conformance-runner/runner.py run -- python3 tools/conformance-runner/replay_adapter.py
REPLAY_BREAK=1 uv run tools/conformance-runner/runner.py run -- python3 tools/conformance-runner/replay_adapter.py
```
