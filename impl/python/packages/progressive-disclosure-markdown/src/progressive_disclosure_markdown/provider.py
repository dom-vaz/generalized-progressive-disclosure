"""The Markdown provider: parses a document once, then grows its Material one level at a time."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from progressive_disclosure import (
    BudgetDeclaration,
    Cost,
    Extension,
    Material,
    Strata,
    Unit,
    UnitId,
)

MANIFEST_MAJOR = 1
STRATA = Strata.chain("document", "h1", "h2", "h3", "h4", "h5", "h6", "text")
BUDGET = BudgetDeclaration("words", "words", "gradient")

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass
class _Node:
    id: str
    level: int
    title: str
    body: list[str] = field(default_factory=list)
    children: list[_Node] = field(default_factory=list)


def _words(text: str) -> int:
    return len(text.split())


def _lead(body: str) -> str:
    for para in re.split(r"\n\s*\n", body.strip()):
        if para.strip():
            return para.strip()
    return ""


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "section"


class MarkdownProvider:
    """A Material Provider (and Payload Source) for one Markdown document."""

    manifest_major = MANIFEST_MAJOR

    def __init__(self, text: str, name: str = "document", namespace: str = "") -> None:
        """`namespace`, if given, prefixes every unit id with `namespace:`, so that the units of
        many documents can share one Material."""
        self.name = name
        self._ns = f"{namespace}:" if namespace else ""
        self._root = self._parse(text)
        self._units: dict[UnitId, Unit] = {}
        self._children: dict[UnitId, list[Unit]] = {}
        self._walk(self._root, None)

    # --- the seams
    def build(self) -> Material:
        """The first Material: the document root alone, with its covers `pending`."""
        return Material(STRATA, (BUDGET,), (self._units[self._root.id],), ())

    def extend(self, unit: Unit) -> Extension:
        kids = self._children[unit.id]
        return Extension(tuple(kids), tuple((k.id, unit.id) for k in kids))

    def payload(self, unit: UnitId) -> object:
        return self._units[unit].payload

    # --- for tests and the conformance oracles
    def unit(self, unit: UnitId) -> Unit:
        return self._units[unit]

    def all_covers(self, unit: UnitId) -> list[UnitId]:
        return [k.id for k in self._children[unit]]

    # --- parsing
    def _parse(self, text: str) -> _Node:
        root = _Node(f"{self._ns}doc", 0, self.name)
        stack = [root]
        used: set[str] = {root.id}
        fenced = False
        for line in text.splitlines():
            if _FENCE.match(line):
                fenced = not fenced
            m = None if fenced else _HEADING.match(line)
            if not m:
                stack[-1].body.append(line)
                continue
            level, title = len(m.group(1)), m.group(2)
            while stack[-1].level >= level:
                stack.pop()
            parent = stack[-1]
            slug = _slug(title)
            base = f"{parent.id}/{slug}" if parent is not root else f"{self._ns}{slug}"
            sid, n = base, 2
            while sid in used:
                sid, n = f"{base}-{n}", n + 1
            used.add(sid)
            node = _Node(sid, level, title)
            stack[-1].children.append(node)
            stack.append(node)
        if root.children and not "".join(root.body).strip() and len(root.children) == 1:
            root.title = root.children[0].title
        return root

    def _walk(self, node: _Node, parent: _Node | None) -> None:
        body = "\n".join(node.body).strip()
        if node.level == 0:
            head, stratum = node.title, "document"
        else:
            head, stratum = f"{'#' * node.level} {node.title}", f"h{node.level}"
        lead = _lead(body)
        view = f"{head}\n\n{lead}" if lead else head
        kids: list[Unit] = []
        for child in node.children:
            self._walk(child, node)
            kids.append(self._units[child.id])
        if body and body != lead:
            text = Unit(
                f"{node.id}#text",
                "text",
                f"full text, {_words(body)} words",
                {"words": Cost(_words(body))},
                "complete",
                body,
            )
            self._units[text.id] = text
            self._children[text.id] = []
            kids.append(text)
        self._units[node.id] = Unit(
            node.id,
            stratum,
            node.title,
            {"words": Cost(_words(view))},
            "pending" if kids else "complete",
            view,
        )
        self._children[node.id] = kids
