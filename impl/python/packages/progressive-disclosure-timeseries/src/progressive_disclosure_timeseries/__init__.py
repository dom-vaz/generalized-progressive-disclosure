"""Level of detail over a numeric time series, with a host that infers its demands.

This package demonstrates Generalized Progressive Disclosure on a non-text payload with a
push-driven host. The payload of a unit is a numeric aggregate of one interval of the series:

    {"start": 0, "end": 1440, "min": ..., "max": ..., "mean": ..., "n": 1440}

Each stratum is a bucket size, coarse to fine (for example 1440, 60, 10, 1 samples). A
bucket covers the buckets of the next size inside it. An aggregate is a complete view of its
interval at a lower fidelity (condition C2), and a finer aggregate can never contradict it:
its minimum and maximum lie inside the coarser range (obligation O-2, which `contradicts`
checks).

`ZoomHost` never asks a person which units to disclose. It infers each demand from a
viewport — an interval and a number of pixels — and it withdraws detail outside the
viewport when the budget needs room. The core cannot tell the difference (manifest M1.2,
M4.2).
"""

from .host import Row, ZoomHost
from .oracle import contradicts
from .provider import BUDGET, MANIFEST_MAJOR, SeriesProvider

__all__ = ["BUDGET", "MANIFEST_MAJOR", "Row", "SeriesProvider", "ZoomHost", "contradicts"]
__version__ = "1.0.0rc1"
