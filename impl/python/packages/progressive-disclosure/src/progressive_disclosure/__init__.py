"""Progressive Disclosure: the reference implementation of the manifest.

The normative names of the manifest (M2.1) are used as they are: `Unit`, `Stratum`,
`Material`, `refines` (a method of `Material`), `Budget`, `Demand`, `State`, `Episode`,
`Frontier`, and `Selector`.
"""

from .core import AvailableUnit, Budget, Frontier, OpenRefused, SearchTarget, State
from .demands import (
    Close,
    Demand,
    DemandAccepted,
    DemandRejected,
    Disclose,
    EpisodeOpened,
    EpisodeStopped,
    Event,
    LimitCrossed,
    MaterialExtended,
    Search,
    UnitDisclosed,
    UnitWithdrawn,
    Withdraw,
)
from .episode import AsyncEpisode, Episode, ReplayMismatch
from .model import BudgetDeclaration, Cost, Material, Strata, Stratum, Unit, UnitId
from .plugins import (
    AsyncMaterialProvider,
    AsyncSelector,
    Extension,
    InMemoryPayloadSource,
    MaterialProvider,
    NoExtension,
    PayloadSource,
    SearchResult,
    Selector,
)

__version__ = "1.0.0rc1"
MANIFEST_VERSION = "1.0.0"

__all__ = [
    "MANIFEST_VERSION",
    "AsyncEpisode",
    "AsyncMaterialProvider",
    "AsyncSelector",
    "AvailableUnit",
    "Budget",
    "BudgetDeclaration",
    "Close",
    "Cost",
    "Demand",
    "DemandAccepted",
    "DemandRejected",
    "Disclose",
    "Episode",
    "EpisodeOpened",
    "EpisodeStopped",
    "Event",
    "Extension",
    "Frontier",
    "InMemoryPayloadSource",
    "LimitCrossed",
    "Material",
    "MaterialExtended",
    "MaterialProvider",
    "NoExtension",
    "OpenRefused",
    "PayloadSource",
    "ReplayMismatch",
    "Search",
    "SearchResult",
    "SearchTarget",
    "Selector",
    "State",
    "Strata",
    "Stratum",
    "Unit",
    "UnitDisclosed",
    "UnitId",
    "UnitWithdrawn",
    "Withdraw",
]
