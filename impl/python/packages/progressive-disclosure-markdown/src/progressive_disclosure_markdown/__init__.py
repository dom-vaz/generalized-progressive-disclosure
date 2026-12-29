"""Document navigation over Markdown: a plug-in set for progressive-disclosure.

The provider parses a document once, when you construct it (the corpus behind the seam,
manifest Annex A.2). Each Episode then grows its Material one level at a time:

    document  ->  sections (h1..h6)  ->  the full text of a section

A section's coarse view is its heading and its first paragraph, copied from its own text.
Nothing is summarized, so a coarse unit cannot contradict a finer one (obligation O-2). The
budget is `words`, a gradient: reading more costs time, and never fails.
"""

from .provider import BUDGET, MANIFEST_MAJOR, STRATA, MarkdownProvider
from .sample import sample_document

__all__ = ["BUDGET", "MANIFEST_MAJOR", "STRATA", "MarkdownProvider", "sample_document"]
__version__ = "1.0.0rc1"
