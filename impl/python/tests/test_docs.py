"""Every code sample in the documentation runs in continuous integration.

The python blocks of one file run in order, in one namespace, so a guide can build up step by
step. A block after the line `<!-- docs: skip -->` is not run; that marker is visible in the
source on purpose. Every json block must parse.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
FILES = sorted(
    [
        ROOT / "README.md",
        *(ROOT / "docs").glob("*.md"),
        *(ROOT / "impl" / "python" / "packages").glob("*/README.md"),
    ]
)
BLOCK = re.compile(r"(<!-- docs: skip -->\s*\n)?```(\w+)[^\n]*\n(.*?)```", re.S)


def blocks(path: pathlib.Path, lang: str) -> list[str]:
    return [
        code for skip, kind, code in BLOCK.findall(path.read_text()) if kind == lang and not skip
    ]


@pytest.mark.parametrize("path", FILES, ids=[str(p.relative_to(ROOT)) for p in FILES])
def test_python_samples_run(path: pathlib.Path) -> None:
    namespace: dict[str, object] = {"__name__": "docs"}
    for n, code in enumerate(blocks(path, "python"), 1):
        try:
            exec(compile(code, f"{path.name}#block{n}", "exec"), namespace)
        except Exception as e:
            pytest.fail(f"{path.name}, python block {n}: {type(e).__name__}: {e}")


@pytest.mark.parametrize("path", FILES, ids=[str(p.relative_to(ROOT)) for p in FILES])
def test_json_samples_parse(path: pathlib.Path) -> None:
    for n, code in enumerate(blocks(path, "json"), 1):
        try:
            json.loads(code)  # one JSON document
        except json.JSONDecodeError:
            for line in filter(str.strip, code.splitlines()):  # or JSON lines, one per message
                try:
                    json.loads(line)
                except json.JSONDecodeError as e:
                    pytest.fail(f"{path.name}, json block {n}: {e}: {line}")


def test_there_are_docs_to_check() -> None:
    assert (ROOT / "README.md").exists() and len(FILES) >= 7
