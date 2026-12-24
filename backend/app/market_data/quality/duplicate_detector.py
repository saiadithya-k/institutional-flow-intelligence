"""Bounded duplicate event detector with payload-aware identity."""

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Any


class DuplicateDetector:
    """Detects exact duplicate events using bounded LRU + time-window retention."""

    def __init__(
        self,
        *,
        max_entries: int = 50_000,
        retention_seconds: int = 3600,
    ) -> None:
        self.max_entries = max_entries
        self.retention_seconds = retention_seconds
        self._seen: OrderedDict[str, datetime] = OrderedDict()

    @staticmethod
    def build_fingerprint(payload: dict[str, Any]) -> str:
        """Compute deterministic SHA-256 fingerprint of relevant observation fields."""
        encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()[:24]

    def _evict_expired(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self.retention_seconds)
        while self._seen:
            oldest_key, oldest_ts = next(iter(self._seen.items()))
            if oldest_ts < cutoff or len(self._seen) > self.max_entries:
                self._seen.popitem(last=False)
            else:
                break

    def check_and_record(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        source_timestamp_utc: datetime | None,
        event_type: str,
        sequence_id: int | None,
        payload_fingerprint: str,
        now: datetime | None = None,
    ) -> bool:
        """Return True if duplicate; otherwise record identity and return False."""
        current = now or datetime.now(timezone.utc)
        self._evict_expired(current)

        ts_part = source_timestamp_utc.isoformat() if source_timestamp_utc else "none"
        seq_part = str(sequence_id) if sequence_id is not None else "none"
        identity = f"{provider_code}|{instrument_key}|{ts_part}|{event_type}|{seq_part}|{payload_fingerprint}"

        if identity in self._seen:
            self._seen.move_to_end(identity)
            return True

        self._seen[identity] = current
        if len(self._seen) > self.max_entries:
            self._seen.popitem(last=False)
        return False

    def __len__(self) -> int:
        return len(self._seen)
