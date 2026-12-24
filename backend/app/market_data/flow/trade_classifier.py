"""Aggressor-side trade classifier combining Explicit, Quote Rule, Tick Rule, and Combined Inference."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.market_data.flow.confidence import compute_classification_confidence
from app.market_data.flow.enums import (
    AggressorSide,
    ClassificationMethod,
    ConfidenceCategory,
)
from app.market_data.flow.quote_inference import infer_aggressor_from_quote
from app.market_data.flow.schemas import (
    NormalizedTradeObservation,
    TradeFlowClassificationResult,
    TradeFlowObservabilityMetrics,
)


@dataclass
class _InstrumentTickState:
    last_price: Decimal
    last_timestamp: datetime
    last_nonzero_direction: AggressorSide = AggressorSide.UNKNOWN


class TradeFlowClassifier:
    """Provider-independent trade aggressor classifier with bounded per-instrument tick history."""

    def __init__(
        self,
        *,
        max_quote_age_seconds: float = 5.0,
        max_quote_future_skew_seconds: float = 0.0,
        max_tick_gap_seconds: float = 300.0,
        max_instruments: int = 10_000,
    ) -> None:
        self.max_quote_age_seconds = max_quote_age_seconds
        self.max_quote_future_skew_seconds = max_quote_future_skew_seconds
        self.max_tick_gap_seconds = max_tick_gap_seconds
        self.max_instruments = max_instruments
        self._tick_state: OrderedDict[str, _InstrumentTickState] = OrderedDict()
        self.metrics = TradeFlowObservabilityMetrics()

    def _evaluate_tick_rule(
        self,
        obs: NormalizedTradeObservation,
    ) -> tuple[AggressorSide, bool, str]:
        """Apply per-instrument tick rule without bridging stale gaps or other instruments."""
        key = f"{obs.provider_code}|{obs.provider_instrument_key}"
        state = self._tick_state.get(key)
        if state is None:
            self._tick_state[key] = _InstrumentTickState(
                last_price=obs.trade_price,
                last_timestamp=obs.source_timestamp,
            )
            if len(self._tick_state) > self.max_instruments:
                self._tick_state.popitem(last=False)
            return AggressorSide.UNKNOWN, False, "No prior trade for this instrument."

        self._tick_state.move_to_end(key)
        gap = (obs.source_timestamp - state.last_timestamp).total_seconds()
        if gap < 0:
            return AggressorSide.UNKNOWN, False, "Out-of-order trade timestamp; prior tick ignored."
        if gap > self.max_tick_gap_seconds:
            state.last_price = obs.trade_price
            state.last_timestamp = obs.source_timestamp
            state.last_nonzero_direction = AggressorSide.UNKNOWN
            return AggressorSide.UNKNOWN, False, f"Tick gap ({gap:.1f}s) exceeded max_tick_gap_seconds."

        if obs.trade_price > state.last_price:
            side = AggressorSide.BUY_INITIATED
            state.last_price = obs.trade_price
            state.last_timestamp = obs.source_timestamp
            state.last_nonzero_direction = side
            return side, False, "Price uptick relative to prior valid trade."

        if obs.trade_price < state.last_price:
            side = AggressorSide.SELL_INITIATED
            state.last_price = obs.trade_price
            state.last_timestamp = obs.source_timestamp
            state.last_nonzero_direction = side
            return side, False, "Price downtick relative to prior valid trade."

        # Unchanged price: use documented prior non-zero tick direction if valid
        state.last_timestamp = obs.source_timestamp
        if state.last_nonzero_direction != AggressorSide.UNKNOWN:
            return (
                state.last_nonzero_direction,
                True,
                f"Zero-tick continuation using prior {state.last_nonzero_direction.value}.",
            )
        return AggressorSide.UNKNOWN, False, "Unchanged price with no prior non-zero tick direction."

    @staticmethod
    def _evaluate_explicit_side(
        obs: NormalizedTradeObservation,
    ) -> tuple[AggressorSide, bool, str]:
        """Evaluate documented provider-supplied aggressor fields."""
        if obs.is_buyer_maker is not None:
            # Exchange semantics: is_buyer_maker=True => buyer was maker => seller aggressed
            side = (
                AggressorSide.SELL_INITIATED
                if obs.is_buyer_maker
                else AggressorSide.BUY_INITIATED
            )
            return side, True, f"Derived from verified is_buyer_maker={obs.is_buyer_maker}."

        if obs.explicit_aggressor_side is not None:
            raw_val = obs.explicit_aggressor_side.strip().upper()
            if raw_val in ("BUY", "BUY_INITIATED", "B"):
                return AggressorSide.BUY_INITIATED, True, f"Explicit provider side '{raw_val}'."
            if raw_val in ("SELL", "SELL_INITIATED", "S"):
                return AggressorSide.SELL_INITIATED, True, f"Explicit provider side '{raw_val}'."
            return (
                AggressorSide.UNKNOWN,
                True,
                f"Unsupported explicit provider aggressor value '{obs.explicit_aggressor_side}'.",
            )
        return AggressorSide.UNKNOWN, False, ""

    def classify(
        self,
        obs: NormalizedTradeObservation,
        *,
        validation_status: str = "ACCEPTED",
    ) -> TradeFlowClassificationResult:
        """Classify aggressor side, confidence, and decimal signed trade value."""
        notes: list[str] = []
        aggressor_side = AggressorSide.UNKNOWN
        method = ClassificationMethod.UNAVAILABLE
        quote_age: float | None = None
        zero_tick = False

        # Method A: Explicit provider aggressor side
        exp_side, has_explicit, exp_note = self._evaluate_explicit_side(obs)
        if has_explicit:
            aggressor_side = exp_side
            method = (
                ClassificationMethod.EXPLICIT_PROVIDER_SIDE
                if exp_side != AggressorSide.UNKNOWN
                else ClassificationMethod.UNAVAILABLE
            )
            notes.append(exp_note)
            if exp_side != AggressorSide.UNKNOWN:
                self.metrics.explicit_classifications += 1
            else:
                self.metrics.unknown_classifications += 1
            # Still advance tick state cleanly for this instrument
            self._evaluate_tick_rule(obs)
        else:
            # Method B & C: Quote Rule + Tick Rule -> Method D Combined Inference
            q_res = infer_aggressor_from_quote(
                trade_price=obs.trade_price,
                trade_timestamp=obs.source_timestamp,
                bid_price=obs.bid_price_at_trade,
                ask_price=obs.ask_price_at_trade,
                quote_timestamp=obs.quote_timestamp,
                max_quote_age_seconds=self.max_quote_age_seconds,
                max_quote_future_skew_seconds=self.max_quote_future_skew_seconds,
            )
            if q_res.stale_or_invalid:
                self.metrics.stale_quote_comparisons += 1
            if q_res.reason:
                notes.append(q_res.reason)
            quote_age = q_res.quote_age_seconds

            t_side, is_zero_tick, t_note = self._evaluate_tick_rule(obs)
            notes.append(t_note)
            zero_tick = is_zero_tick

            q_side = q_res.side if q_res.usable else AggressorSide.UNKNOWN

            if q_side != AggressorSide.UNKNOWN and t_side != AggressorSide.UNKNOWN:
                method = ClassificationMethod.COMBINED_INFERENCE
                if q_side == t_side:
                    aggressor_side = q_side
                    self.metrics.combined_classifications += 1
                    notes.append(f"Quote and tick rules agree on {aggressor_side.value}.")
                else:
                    aggressor_side = AggressorSide.UNKNOWN
                    self.metrics.conflicting_evidence += 1
                    self.metrics.unknown_classifications += 1
                    notes.append(
                        f"Conflict between quote rule ({q_side.value}) and tick rule ({t_side.value}); classified UNKNOWN."
                    )
            elif q_side != AggressorSide.UNKNOWN:
                aggressor_side = q_side
                method = ClassificationMethod.QUOTE_RULE
                self.metrics.quote_rule_classifications += 1
            elif t_side != AggressorSide.UNKNOWN:
                aggressor_side = t_side
                method = ClassificationMethod.TICK_RULE
                self.metrics.tick_rule_classifications += 1
            else:
                aggressor_side = AggressorSide.UNKNOWN
                method = (
                    ClassificationMethod.QUOTE_RULE
                    if q_res.usable
                    else ClassificationMethod.UNAVAILABLE
                )
                self.metrics.unknown_classifications += 1

        conf_score, conf_cat = compute_classification_confidence(
            aggressor_side=aggressor_side,
            method=method,
            quote_age_seconds=quote_age,
            is_zero_tick_continuation=zero_tick,
        )

        if aggressor_side == AggressorSide.BUY_INITIATED:
            signed_val = obs.trade_value
        elif aggressor_side == AggressorSide.SELL_INITIATED:
            signed_val = -obs.trade_value
        else:
            signed_val = Decimal("0")

        return TradeFlowClassificationResult(
            observation_id=obs.observation_id,
            trade_fingerprint=obs.trade_fingerprint,
            exchange_trade_id=obs.exchange_trade_id,
            instrument_id=obs.instrument_id,
            provider_instrument_key=obs.provider_instrument_key,
            provider_code=obs.provider_code,
            exchange=obs.exchange,
            source_timestamp=obs.source_timestamp,
            received_timestamp=obs.received_timestamp,
            trade_price=obs.trade_price,
            trade_quantity=obs.trade_quantity,
            trade_value=obs.trade_value,
            signed_trade_value=signed_val,
            aggressor_side=aggressor_side,
            classification_method=method,
            confidence_score=conf_score,
            confidence_category=conf_cat,
            bid_price_at_trade=obs.bid_price_at_trade,
            ask_price_at_trade=obs.ask_price_at_trade,
            quote_timestamp=obs.quote_timestamp,
            validation_status=validation_status,
            evidence_notes=notes,
            data_classification=obs.data_classification,
            entitlement_reference=obs.entitlement_reference,
        )
