"""Bounded out-of-order and sequence-gap detector."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime

from app.market_data.quality.enums import QualityReasonCode


@dataclass
class _InstrumentSeqState:
    last_source_ts: datetime | None = None
    last_sequence_id: int | None = None


class SequenceTracker:
    """Tracks per-instrument source timestamps and sequence numbers within bounded memory."""

    def __init__(self, *, max_instruments: int = 10_000) -> None:
        self.max_instruments = max_instruments
        self._state: OrderedDict[str, _InstrumentSeqState] = OrderedDict()

    def evaluate(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        source_timestamp_utc: datetime | None,
        sequence_id: int | None = None,
        is_reconnect_snapshot: bool = False,
    ) -> list[QualityReasonCode]:
        """Check for out-of-order timestamps, sequence gaps, or replayed reconnect frames."""
        key = f"{provider_code}|{instrument_key}"
        reasons: list[QualityReasonCode] = []

        state = self._state.get(key)
        if state is None:
            state = _InstrumentSeqState(
                last_source_ts=source_timestamp_utc,
                last_sequence_id=sequence_id,
            )
            self._state[key] = state
            if len(self._state) > self.max_instruments:
                self._state.popitem(last=False)
            return reasons

        self._state.move_to_end(key)

        if source_timestamp_utc is not None and state.last_source_ts is not None:
            if source_timestamp_utc < state.last_source_ts:
                reasons.append(
                    QualityReasonCode.REPLAYED_EVENT
                    if is_reconnect_snapshot
                    else QualityReasonCode.OUT_OF_ORDER_EVENT
                )
            elif source_timestamp_utc > state.last_source_ts:
                state.last_source_ts = source_timestamp_utc
        elif source_timestamp_utc is not None and state.last_source_ts is None:
            state.last_source_ts = source_timestamp_utc

        if sequence_id is not None and state.last_sequence_id is not None:
            if sequence_id < state.last_sequence_id:
                code = (
                    QualityReasonCode.REPLAYED_EVENT
                    if is_reconnect_snapshot
                    else QualityReasonCode.OUT_OF_ORDER_EVENT
                )
                if code not in reasons:
                    reasons.append(code)
            elif sequence_id > state.last_sequence_id + 1:
                reasons.append(QualityReasonCode.SEQUENCE_GAP)
                state.last_sequence_id = sequence_id
            elif sequence_id > state.last_sequence_id:
                state.last_sequence_id = sequence_id
        elif sequence_id is not None and state.last_sequence_id is None:
            state.last_sequence_id = sequence_id

        return reasons
