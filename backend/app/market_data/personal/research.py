"""Personal research microstructure analytics and virtual-only paper-trading checks for Upstox."""

from decimal import Decimal
from typing import Any

from app.core.config import Settings
from app.entitlements.enums import DataAccessScope, DataPurpose
from app.entitlements.policy import (
    DataAccessDeniedError,
    DataAccessPolicyService,
    enforce_derived_output_access,
)
from app.entitlements.schemas import AccessDecision, DerivedOutputLineage
from app.market_data.providers.upstox.constants import UPSTOX_PROVIDER_CODE
from app.market_data.providers.upstox.schemas import UpstoxCandle, UpstoxDepthLevel

_DISCLAIMER = (
    "Microstructure indicator derived from personal Upstox feed data only. "
    "Order-book depth and volume do NOT reveal institutional identities or prove institutional activity."
)


def compute_bid_ask_imbalance(
    depth: list[UpstoxDepthLevel],
    *,
    policy_service: DataAccessPolicyService | None,
    requested_scope: DataAccessScope = DataAccessScope.PERSONAL,
) -> dict[str, Any]:
    """Compute top-of-book and multi-level depth imbalance under PERSONAL entitlement."""
    lineage = DerivedOutputLineage(source_providers=[UPSTOX_PROVIDER_CODE], output_name="bid_ask_imbalance")
    enforce_derived_output_access(
        policy_service,
        lineage,
        requested_scope=requested_scope,
        purpose=DataPurpose.ANALYTICS,
    )
    total_bid = sum(level.bid_quantity for level in depth)
    total_ask = sum(level.ask_quantity for level in depth)
    denom = total_bid + total_ask
    imbalance = Decimal(total_bid - total_ask) / Decimal(denom) if denom > 0 else Decimal("0")
    return {
        "imbalance": float(round(imbalance, 6)),
        "total_bid_qty": total_bid,
        "total_ask_qty": total_ask,
        "levels_used": len(depth),
        "lineage": lineage.model_dump(),
        "disclaimer": _DISCLAIMER,
    }


def compute_intraday_momentum(
    candles: list[UpstoxCandle],
    *,
    policy_service: DataAccessPolicyService | None,
    requested_scope: DataAccessScope = DataAccessScope.PERSONAL,
) -> dict[str, Any]:
    """Compute simple intraday price return and cumulative volume under PERSONAL entitlement."""
    lineage = DerivedOutputLineage(source_providers=[UPSTOX_PROVIDER_CODE], output_name="intraday_momentum")
    enforce_derived_output_access(
        policy_service,
        lineage,
        requested_scope=requested_scope,
        purpose=DataPurpose.ANALYTICS,
    )
    if not candles:
        return {
            "return_pct": 0.0,
            "cumulative_volume": 0,
            "bars": 0,
            "lineage": lineage.model_dump(),
            "disclaimer": _DISCLAIMER,
        }
    ordered = sorted(candles, key=lambda c: c.open_time_utc)
    first_open = ordered[0].open
    last_close = ordered[-1].close
    ret = ((last_close - first_open) / first_open) * Decimal("100") if first_open > 0 else Decimal("0")
    return {
        "return_pct": float(round(ret, 4)),
        "cumulative_volume": sum(c.volume for c in ordered),
        "bars": len(ordered),
        "lineage": lineage.model_dump(),
        "disclaimer": _DISCLAIMER,
    }


def validate_personal_paper_trading_access(
    *,
    settings: Settings,
    policy_service: DataAccessPolicyService | None,
    requested_scope: DataAccessScope = DataAccessScope.PERSONAL,
) -> AccessDecision:
    """Verify virtual-only paper trading eligibility for Upstox personal research data."""
    if settings.ENABLE_LIVE_TRADING:
        raise ValueError("Live trading is strictly disabled in Institutional Flow Intelligence.")
    if not settings.ENABLE_PAPER_TRADING:
        raise ValueError("Paper trading is disabled in application settings.")
    if policy_service is None:
        raise DataAccessDeniedError(
            AccessDecision(
                allowed=False,
                provider_code=UPSTOX_PROVIDER_CODE,
                requested_purpose=DataPurpose.PAPER_TRADING,
                requested_scope=requested_scope,
                reason_code="MISSING_AUTHORIZATION_METADATA",  # type: ignore[arg-type]
                human_readable_reason="DataAccessPolicyService is required for personal paper trading.",
            )
        )
    return policy_service.require_access(
        UPSTOX_PROVIDER_CODE,
        DataPurpose.PAPER_TRADING,
        requested_scope,
    )
