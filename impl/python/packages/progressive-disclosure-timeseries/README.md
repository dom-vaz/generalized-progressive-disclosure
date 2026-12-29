# progressive-disclosure-timeseries

Level-of-detail navigation over numeric time series for [`progressive-disclosure`](../progressive-disclosure/). Each unit's payload is a summary aggregate (`min`, `max`, `mean`, `n`) over an interval. `ZoomHost` infers `Disclose` and `Withdraw` demands automatically from a viewport, so the consumer never names a unit manually.

> **Install from Git (until published to PyPI):** add `progressive-disclosure` from Git first, then `progressive-disclosure-timeseries` — see [`docs/quickstart.md`](../../../../docs/quickstart.md).

```python
import math

from progressive_disclosure import Episode
from progressive_disclosure_timeseries import SeriesProvider, ZoomHost

values = [20 + 5 * math.sin(minute / 120) for minute in range(1440)]  # one day, per minute
series = SeriesProvider(values, sizes=[1440, 60, 10, 1])
ep = Episode.open(series.build(), {"rows": 120}, provider=series)
host = ZoomHost(ep, series, pixels=48)

day_rows = host.show(0, 1440)  # whole day at hourly resolution (24 rows)
zoom_rows = host.show(600, 630)  # half-hour zoom at 1-minute resolution (30 rows)
assert len(day_rows) == 24 and len(zoom_rows) == 30
```

`ZoomHost` lives in host code rather than a plugin: it owns the eviction policy that withdraws out-of-view detail whenever the row `wall` needs room, keeping the core domain-agnostic.
