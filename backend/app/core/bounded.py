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


class RecentKeys:
    """Remembers the newest `limit` keys, for skipping work that was already done."""

    def __init__(self, limit: int = 20_000) -> None:
        self.limit = limit
        self._keys: dict[str, None] = {}

    def add(self, key: str) -> None:
        put_bounded(self._keys, key, None, self.limit)

    def __contains__(self, key: object) -> bool:
        return key in self._keys

    def __len__(self) -> int:
        return len(self._keys)
