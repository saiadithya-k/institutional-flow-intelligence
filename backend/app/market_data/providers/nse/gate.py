"""Respectful rate-limit and anti-bot availability gate for NSE/BSE public endpoints."""

import asyncio
from datetime import datetime, timezone
import time

from app.market_data.providers.nse.schemas import ExchangeAvailabilityReport


class NseBseAccessGate:
    """Enforces polite request spacing and records blocks without bypassing anti-bot controls."""

    def __init__(self, *, min_interval_seconds: float = 1.0) -> None:
        self.min_interval_seconds = max(0.0, min_interval_seconds)
        self._last_request_ts: float = 0.0
        self.availability_history: list[ExchangeAvailabilityReport] = []

    async def wait_for_slot(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_request_ts
        if elapsed < self.min_interval_seconds:
            await asyncio.sleep(self.min_interval_seconds - elapsed)
        self._last_request_ts = time.monotonic()

    def record_status(
        self,
        *,
        source_code: str,
        exchange_code: str,
        endpoint: str,
        status_code: int | None,
        error: str | None = None,
    ) -> ExchangeAvailabilityReport:
        if status_code in (401, 403, 429):
            rep = ExchangeAvailabilityReport(
                source_code=source_code,
                exchange_code=exchange_code,
                endpoint=endpoint,
                available=False,
                status_code=status_code,
                limitation_reason=f"Access restricted (HTTP {status_code}); no anti-bot bypass attempted.",
                checked_at=datetime.now(timezone.utc),
            )
        elif status_code is not None and 200 <= status_code < 300:
            rep = ExchangeAvailabilityReport(
                source_code=source_code,
                exchange_code=exchange_code,
                endpoint=endpoint,
                available=True,
                status_code=status_code,
                checked_at=datetime.now(timezone.utc),
            )
        else:
            rep = ExchangeAvailabilityReport(
                source_code=source_code,
                exchange_code=exchange_code,
                endpoint=endpoint,
                available=False,
                status_code=status_code,
                limitation_reason=error or f"Unavailable (status={status_code})",
                checked_at=datetime.now(timezone.utc),
            )
        self.availability_history.append(rep)
        return rep

