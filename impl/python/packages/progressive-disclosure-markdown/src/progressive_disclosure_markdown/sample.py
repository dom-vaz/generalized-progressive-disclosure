"""The bundled sample document."""

from importlib.resources import files


def sample_document() -> str:
    """A small policy document, for examples and for the conformance oracles."""
    return (files("progressive_disclosure_markdown") / "sample.md").read_text(encoding="utf-8")
