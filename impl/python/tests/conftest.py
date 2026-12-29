import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
CASES = sorted((ROOT / "spec" / "conformance" / "cases").glob("*.json"))


@pytest.fixture(params=CASES, ids=[c.stem for c in CASES])
def case(request: pytest.FixtureRequest) -> dict:
    return json.loads(request.param.read_text())
