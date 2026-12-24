"""Temporal stability and display-only smoothing (never hides quality failures)."""

from app.market_data.flow_scoring.enums import ScoreStatus
from app.market_data.flow_scoring.schemas import FlowStrengthConfig


class ScoreStabilityTracker:
    """Tracks prior scores per (provider, instrument, timeframe) for display-only EMA smoothing."""

    def __init__(self, config: FlowStrengthConfig) -> None:
        self.config = config
        self._state: dict[tuple[str, str, str], dict[str, float]] = {}

    def apply(
        self,
        *,
        provider_code: str,
        instrument_key: str,
        timeframe: str,
        raw_buying: float,
        raw_selling: float,
        raw_intensity: float,
        raw_net_bias: float,
        score_status: ScoreStatus,
    ) -> tuple[float | None, float | None, float | None, float | None, float | None, str]:
        """Return (smoothed_buy, smoothed_sell, smoothed_intensity, prev_bias, bias_change, trend)."""
        key = (provider_code, instrument_key, timeframe)
        prev = self._state.get(key)

        # Never allow smoothing to mask a quality/eligibility failure
        if score_status in (
            ScoreStatus.INVALID,
            ScoreStatus.STALE,
            ScoreStatus.REBUILDING,
            ScoreStatus.UNSUPPORTED_PROVIDER,
        ):
            prev_bias = prev["net_bias"] if prev else None
            return None, None, None, prev_bias, None, "SUPPRESSED"

        alpha = self.config.smoothing_alpha
        if prev is None:
            sm_buy = round(raw_buying, 2)
            sm_sell = round(raw_selling, 2)
            sm_int = round(raw_intensity, 2)
            prev_bias = None
            bias_change = None
            trend = "INITIAL"
        else:
            sm_buy = round(alpha * raw_buying + (1.0 - alpha) * prev["buying"], 2)
            sm_sell = round(alpha * raw_selling + (1.0 - alpha) * prev["selling"], 2)
            sm_int = round(alpha * raw_intensity + (1.0 - alpha) * prev["intensity"], 2)
            prev_bias = round(prev["net_bias"], 2)
            bias_change = round(raw_net_bias - prev_bias, 2)
            if bias_change >= 5.0:
                trend = "STRENGTHENING_BUY"
            elif bias_change <= -5.0:
                trend = "STRENGTHENING_SELL"
            else:
                trend = "STABLE"

        self._state[key] = {
            "buying": sm_buy,
            "selling": sm_sell,
            "intensity": sm_int,
            "net_bias": raw_net_bias,
        }
        return sm_buy, sm_sell, sm_int, prev_bias, bias_change, trend
