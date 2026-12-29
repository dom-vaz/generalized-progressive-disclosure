"""The id of a bucket is "size@start". Shared by the provider and the host."""

from progressive_disclosure import UnitId


def bucket_id(size: int, start: int) -> UnitId:
    return f"{size}@{start}"


def bucket_span(unit_id: UnitId) -> tuple[int, int, int]:
    size, start = (int(x) for x in unit_id.split("@"))
    return size, start, start + size
