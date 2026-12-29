"""The conformance suite, run through the shared runner, for both surfaces."""

import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
RUNNER = ROOT / "tools" / "conformance-runner" / "runner.py"
ADAPTER = ROOT / "impl" / "python" / "conformance" / "adapter.py"

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="the runner needs uv")


def runner(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "-q", str(RUNNER), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=600,
    )


@pytest.mark.parametrize("surface", [[], ["--async"]], ids=["sync", "async"])
def test_suite_passes(surface: list[str]) -> None:
    r = runner("run", "--", sys.executable, str(ADAPTER), *surface)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 failed" in r.stdout


def test_obligations_of_the_markdown_plugins() -> None:
    r = runner("obligations", "--", sys.executable, str(ADAPTER))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "O-3: pass" in r.stdout and "O-4: pass" in r.stdout
