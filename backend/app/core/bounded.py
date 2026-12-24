"""Helpers that stop in-memory collections from growing without limit."""

from collections.abc import MutableMapping
from typing import TypeVar

K = TypeVar("K")
V = TypeVar("V")


def put_bounded(items: MutableMapping[K, V], key: K, value: V, limit: int) -> None:
    """Set a key, then drop the oldest entries above `limit`. Updating a key keeps its position."""
    items[key] = value
    while len(items) > limit:
        del items[next(iter(items))]
