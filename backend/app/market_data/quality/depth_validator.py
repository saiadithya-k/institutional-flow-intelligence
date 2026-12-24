"""Bid/ask and multi-level market-depth validation for Full and Full-D30 observations."""

from dataclasses import dataclass, field
import math

from app.market_data.quality.enums import QualityReasonCode
from app.market_data.quality.schemas import NormalizedDepthLevel

MAX_DEPTH_QUANTITY = 10_000_000_000


@dataclass
class DepthValidationReport:
    """Structured result of validating market depth levels."""

    hard_failure: bool = False
    score: float = 100.0
    spread: float | None = None
    reason_codes: list[QualityReasonCode] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_market_depth(
    depth: list[NormalizedDepthLevel],
    *,
    feed_mode: str = "ltpc",
    wide_spread_ratio: float = 0.05,
) -> DepthValidationReport:
    """Validate depth levels, ordering, duplicates, overflow, and spread classification."""
    report = DepthValidationReport()
    if not depth:
        if feed_mode in ("full", "full_d30"):
            report.reason_codes.append(QualityReasonCode.EMPTY_DEPTH)
            report.warnings.append(f"Empty depth snapshot for '{feed_mode}' feed mode.")
            report.score = 80.0
        return report

    seen_bids: set[float] = set()
    seen_asks: set[float] = set()
    prev_bid: float | None = None
    prev_ask: float | None = None

    for idx, lvl in enumerate(depth):
        bp = float(lvl.bid_price)
        ap = float(lvl.ask_price)
        bq = int(lvl.bid_quantity)
        aq = int(lvl.ask_quantity)

        if not (math.isfinite(bp) and math.isfinite(ap)) or bp < 0 or ap < 0:
            report.hard_failure = True
            if QualityReasonCode.INVALID_PRICE not in report.reason_codes:
                report.reason_codes.append(QualityReasonCode.INVALID_PRICE)
            report.warnings.append(f"Invalid depth price at level {idx}.")
            report.score = 0.0
            continue

        if bq < 0 or aq < 0:
            report.hard_failure = True
            if QualityReasonCode.NEGATIVE_DEPTH_QUANTITY not in report.reason_codes:
                report.reason_codes.append(QualityReasonCode.NEGATIVE_DEPTH_QUANTITY)
            report.warnings.append(f"Negative depth quantity at level {idx}.")
            report.score = 0.0
            continue

        if bq > MAX_DEPTH_QUANTITY or aq > MAX_DEPTH_QUANTITY:
            report.hard_failure = True
            if QualityReasonCode.QUANTITY_OVERFLOW not in report.reason_codes:
                report.reason_codes.append(QualityReasonCode.QUANTITY_OVERFLOW)
            report.warnings.append(f"Depth quantity overflow at level {idx}.")
            report.score = 0.0
            continue

        if bp > 0:
            if bp in seen_bids:
                if QualityReasonCode.DUPLICATE_DEPTH_LEVEL not in report.reason_codes:
                    report.reason_codes.append(QualityReasonCode.DUPLICATE_DEPTH_LEVEL)
                report.warnings.append(f"Duplicate bid price {bp} at level {idx}.")
                report.score = min(report.score, 75.0)
            seen_bids.add(bp)
            if prev_bid is not None and bp > prev_bid:
                report.hard_failure = True
                if QualityReasonCode.INVALID_DEPTH_ORDERING not in report.reason_codes:
                    report.reason_codes.append(QualityReasonCode.INVALID_DEPTH_ORDERING)
                report.warnings.append(f"Bid levels out of descending order at level {idx}.")
                report.score = 25.0
            prev_bid = bp

        if ap > 0:
            if ap in seen_asks:
                if QualityReasonCode.DUPLICATE_DEPTH_LEVEL not in report.reason_codes:
                    report.reason_codes.append(QualityReasonCode.DUPLICATE_DEPTH_LEVEL)
                report.warnings.append(f"Duplicate ask price {ap} at level {idx}.")
                report.score = min(report.score, 75.0)
            seen_asks.add(ap)
            if prev_ask is not None and ap < prev_ask:
                report.hard_failure = True
                if QualityReasonCode.INVALID_DEPTH_ORDERING not in report.reason_codes:
                    report.reason_codes.append(QualityReasonCode.INVALID_DEPTH_ORDERING)
                report.warnings.append(f"Ask levels out of ascending order at level {idx}.")
                report.score = 25.0
            prev_ask = ap

    top = depth[0]
    top_bid = float(top.bid_price)
    top_ask = float(top.ask_price)
    if top_bid > 0 and top_ask > 0:
        spread = round(top_ask - top_bid, 6)
        report.spread = spread
        if spread < 0:
            report.reason_codes.append(QualityReasonCode.CROSSED_MARKET)
            report.warnings.append(f"Crossed market: top bid {top_bid} > top ask {top_ask}.")
            report.score = min(report.score, 75.0)
        elif spread == 0:
            report.reason_codes.append(QualityReasonCode.LOCKED_MARKET)
            report.warnings.append(f"Locked market: top bid == top ask == {top_bid}.")
            report.score = min(report.score, 90.0)
        else:
            mid = (top_bid + top_ask) / 2.0
            if mid > 0 and (spread / mid) > wide_spread_ratio:
                report.reason_codes.append(QualityReasonCode.WIDE_SPREAD)
                report.warnings.append(f"Abnormally wide spread ({spread} vs mid {mid}).")
                report.score = min(report.score, 80.0)

    return report
