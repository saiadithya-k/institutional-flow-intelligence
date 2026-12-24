"""Quote-rule aggressor-side inference with stale-quote and crossed-market protection."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from app.market_data.flow.enums import AggressorSide


@dataclass
class QuoteInferenceResult:
    """Result of applying the Quote Rule to a trade observation."""

    side: AggressorSide
    usable: bool
    quote_age_seconds: float | None = None
    stale_or_invalid: bool = False
    reason: str = ""
    notes: list[str] = field(default_factory=list)


def infer_aggressor_from_quote(
    *,
    trade_price: Decimal,
    trade_timestamp: datetime,
    bid_price: Decimal | None,
    ask_price: Decimal | None,
    quote_timestamp: datetime | None,
    max_quote_age_seconds: float = 5.0,
    max_quote_future_skew_seconds: float = 0.0,
) -> QuoteInferenceResult:
    """Apply Quote Rule (P >= A -> BUY, P <= B -> SELL, B < P < A -> UNKNOWN) safely."""
    if bid_price is None or ask_price is None:
        return QuoteInferenceResult(
            side=AggressorSide.UNKNOWN,
            usable=False,
            reason="Missing bid or ask price at trade.",
        )
    if (
        not bid_price.is_finite()
        or not ask_price.is_finite()
        or bid_price <= Decimal("0")
        or ask_price <= Decimal("0")
    ):
        return QuoteInferenceResult(
            side=AggressorSide.UNKNOWN,
            usable=False,
            stale_or_invalid=True,
            reason="Invalid non-positive or non-finite bid/ask price.",
        )
    if bid_price > ask_price:
        return QuoteInferenceResult(
            side=AggressorSide.UNKNOWN,
            usable=False,
            stale_or_invalid=True,
            reason=f"Crossed market (bid {bid_price} > ask {ask_price}); quote rule rejected.",
        )
    if quote_timestamp is None:
        return QuoteInferenceResult(
            side=AggressorSide.UNKNOWN,
            usable=False,
            stale_or_invalid=True,
            reason="Missing quote_timestamp; cannot verify quote freshness.",
        )

    age_seconds = (trade_timestamp - quote_timestamp).total_seconds()
    if age_seconds < -max_quote_future_skew_seconds:
        return QuoteInferenceResult(
            side=AggressorSide.UNKNOWN,
            usable=False,
            quote_age_seconds=age_seconds,
            stale_or_invalid=True,
            reason=f"Quote timestamp {quote_timestamp.isoformat()} is after trade timestamp.",
        )
    if age_seconds > max_quote_age_seconds:
        return QuoteInferenceResult(
            side=AggressorSide.UNKNOWN,
            usable=False,
            quote_age_seconds=age_seconds,
            stale_or_invalid=True,
            reason=f"Stale quote (age={age_seconds:.3f}s > max={max_quote_age_seconds}s).",
        )

    if trade_price >= ask_price:
        return QuoteInferenceResult(
            side=AggressorSide.BUY_INITIATED,
            usable=True,
            quote_age_seconds=max(0.0, age_seconds),
            reason=f"Trade price {trade_price} >= ask {ask_price}.",
        )
    if trade_price <= bid_price:
        return QuoteInferenceResult(
            side=AggressorSide.SELL_INITIATED,
            usable=True,
            quote_age_seconds=max(0.0, age_seconds),
            reason=f"Trade price {trade_price} <= bid {bid_price}.",
        )
    return QuoteInferenceResult(
        side=AggressorSide.UNKNOWN,
        usable=True,
        quote_age_seconds=max(0.0, age_seconds),
        reason=f"Trade price {trade_price} strictly inside spread ({bid_price}, {ask_price}).",
    )
