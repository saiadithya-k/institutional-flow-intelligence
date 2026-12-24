"""Fail-closed eligibility filtering for M2.3.6 Sector & Market Aggregation."""

from datetime import datetime, timezone

from app.market_data.aggregation.enums import ExclusionReason
from app.market_data.aggregation.schemas import CompanyFlowInput, ExcludedObservation
from app.market_data.flow.normalization import get_provider_trade_capability
from app.market_data.flow_scoring.enums import ScoreStatus


def _to_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def filter_eligible_company_inputs(
    *,
    inputs: list[CompanyFlowInput],
    target_market: str,
    target_currency: str,
    target_timeframe: str,
    evaluation_cutoff: datetime,
) -> tuple[list[CompanyFlowInput], list[ExcludedObservation], dict[str, int]]:
    """Filter company flow inputs with strict market, currency, timeframe, and look-ahead gates."""
    cutoff_utc = _to_utc(evaluation_cutoff)
    mkt = target_market.strip().upper()
    ccy = target_currency.strip().upper()
    tf = target_timeframe.strip().lower()

    eligible: list[CompanyFlowInput] = []
    excluded: list[ExcludedObservation] = []
    counts = {
        "missing": 0,
        "stale": 0,
        "invalid": 0,
        "unsupported": 0,
        "currency_mismatch": 0,
        "lookahead": 0,
    }
    seen_keys: set[str] = set()

    for item in inputs:
        key = item.provider_instrument_key.strip()
        if key in seen_keys:
            continue

        if item.market.strip().upper() != mkt:
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.MARKET_MISMATCH,
                    details=f"Market {item.market} != {mkt}",
                )
            )
            continue

        if item.currency.strip().upper() != ccy:
            counts["currency_mismatch"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.CURRENCY_MISMATCH,
                    details=f"Currency {item.currency} != {ccy}",
                )
            )
            continue

        if item.timeframe.strip().lower() != tf:
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.TIMEFRAME_MISMATCH,
                    details=f"Timeframe {item.timeframe} != {tf}",
                )
            )
            continue

        cap = get_provider_trade_capability(item.provider_code)
        if cap is not None and not cap.trade_level_supported:
            counts["unsupported"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.UNSUPPORTED_PROVIDER,
                    details=f"Provider {item.provider_code} lacks trade-level capability",
                )
            )
            continue

        if item.score is None:
            counts["missing"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.MISSING_SCORE,
                    details="Missing M2.3.4 flow strength score",
                )
            )
            continue

        sc = item.score
        if _to_utc(sc.window_end) > cutoff_utc:
            counts["lookahead"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.FUTURE_LOOKAHEAD,
                    details="Score window_end exceeds evaluation_cutoff",
                )
            )
            continue

        if sc.score_status == ScoreStatus.UNSUPPORTED_PROVIDER:
            counts["unsupported"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.UNSUPPORTED_PROVIDER,
                    details="Score marked UNSUPPORTED_PROVIDER",
                )
            )
            continue
        if sc.score_status == ScoreStatus.STALE:
            counts["stale"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.STALE_SCORE,
                    details="Score marked STALE",
                )
            )
            continue
        if sc.score_status in (ScoreStatus.INVALID, ScoreStatus.REBUILDING):
            counts["invalid"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=(
                        ExclusionReason.INVALID_SCORE
                        if sc.score_status == ScoreStatus.INVALID
                        else ExclusionReason.REBUILDING_SCORE
                    ),
                    details=f"Score status {sc.score_status.value}",
                )
            )
            continue
        if sc.score_status == ScoreStatus.INSUFFICIENT_DATA:
            counts["missing"] += 1
            excluded.append(
                ExcludedObservation(
                    entity_key=key,
                    provider_code=item.provider_code,
                    reason=ExclusionReason.INSUFFICIENT_DATA,
                    details="Score marked INSUFFICIENT_DATA",
                )
            )
            continue

        seen_keys.add(key)
        eligible.append(item)

    return eligible, excluded, counts
