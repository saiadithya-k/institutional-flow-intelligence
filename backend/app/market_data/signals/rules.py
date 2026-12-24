"""Centralized, versioned, configurable rule registry for M2.3.8."""

from app.market_data.signals.enums import (
    SignalCategory,
    SignalEntityType,
    SignalSeverity,
)
from app.market_data.signals.schemas import SignalRuleDefinition

_LOW_CONF_CATEGORIES = {
    SignalCategory.HIGH_ACTIVITY_LOW_CONFIDENCE,
    SignalCategory.MARKET_LOW_CONFIDENCE,
}


def build_default_rules() -> list[SignalRuleDefinition]:
    """Return default deterministic rules for all 25 company, sector, and market categories."""
    return [
        # Company rules (13)
        SignalRuleDefinition(
            rule_id="RULE_CO_STRONG_BUY",
            category=SignalCategory.STRONG_BUYING_ACTIVITY,
            entity_type=SignalEntityType.COMPANY,
            description="Strong inferred buying pressure with adequate confidence and coverage.",
            metric_threshold=70.0,
            min_evidence_confidence=55.0,
            min_data_coverage=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_STRONG_SELL",
            category=SignalCategory.STRONG_SELLING_ACTIVITY,
            entity_type=SignalEntityType.COMPANY,
            description="Strong inferred selling pressure with adequate confidence and coverage.",
            metric_threshold=70.0,
            min_evidence_confidence=55.0,
            min_data_coverage=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_BUY_INCREASING",
            category=SignalCategory.BUYING_PRESSURE_INCREASING,
            entity_type=SignalEntityType.COMPANY,
            description="Net buying bias increased materially from previous window.",
            metric_threshold=55.0,
            change_threshold=15.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_SELL_INCREASING",
            category=SignalCategory.SELLING_PRESSURE_INCREASING,
            entity_type=SignalEntityType.COMPANY,
            description="Net selling bias increased materially from previous window.",
            metric_threshold=55.0,
            change_threshold=15.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_BUY_WEAKENING",
            category=SignalCategory.BUYING_PRESSURE_WEAKENING,
            entity_type=SignalEntityType.COMPANY,
            description="Previously elevated buying pressure is weakening.",
            metric_threshold=40.0,
            change_threshold=15.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_SELL_WEAKENING",
            category=SignalCategory.SELLING_PRESSURE_WEAKENING,
            entity_type=SignalEntityType.COMPANY,
            description="Previously elevated selling pressure is weakening.",
            metric_threshold=40.0,
            change_threshold=15.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_MTF_BUY",
            category=SignalCategory.MULTI_TIMEFRAME_BUY_CONFIRMATION,
            entity_type=SignalEntityType.COMPANY,
            description="Multi-timeframe buying confirmation across eligible horizons.",
            metric_threshold=65.0,
            min_evidence_confidence=60.0,
            min_eligible_timeframes=3,
            require_confirmation=True,
            min_confirmation_strength=65.0,
            base_severity=SignalSeverity.HIGH,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_MTF_SELL",
            category=SignalCategory.MULTI_TIMEFRAME_SELL_CONFIRMATION,
            entity_type=SignalEntityType.COMPANY,
            description="Multi-timeframe selling confirmation across eligible horizons.",
            metric_threshold=65.0,
            min_evidence_confidence=60.0,
            min_eligible_timeframes=3,
            require_confirmation=True,
            min_confirmation_strength=65.0,
            base_severity=SignalSeverity.HIGH,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_UNUSUAL_ACTIVITY",
            category=SignalCategory.UNUSUAL_HIGH_ACTIVITY,
            entity_type=SignalEntityType.COMPANY,
            description="Unusually high market activity intensity independent of direction.",
            metric_threshold=75.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_HIGH_ACT_LOW_CONF",
            category=SignalCategory.HIGH_ACTIVITY_LOW_CONFIDENCE,
            entity_type=SignalEntityType.COMPANY,
            description="High activity intensity accompanied by low evidence confidence.",
            metric_threshold=70.0,
            secondary_threshold=55.0,  # max confidence ceiling
            min_evidence_confidence=0.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_SHORT_LONG_CONFLICT",
            category=SignalCategory.SHORT_LONG_TIMEFRAME_CONFLICT,
            entity_type=SignalEntityType.COMPANY,
            description="Short-term directional flow conflicts with long-term horizon.",
            metric_threshold=1.0,
            min_evidence_confidence=40.0,
            require_confirmation=True,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_RANK_UP",
            category=SignalCategory.SIGNIFICANT_RANK_IMPROVEMENT,
            entity_type=SignalEntityType.COMPANY,
            description="Significant leaderboard rank improvement.",
            metric_threshold=3.0,  # >= 3 ranks improved
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_CO_RANK_DOWN",
            category=SignalCategory.SIGNIFICANT_RANK_DECLINE,
            entity_type=SignalEntityType.COMPANY,
            description="Significant leaderboard rank decline.",
            metric_threshold=3.0,  # >= 3 ranks declined
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        # Sector rules (6)
        SignalRuleDefinition(
            rule_id="RULE_SEC_BROAD_BUY",
            category=SignalCategory.SECTOR_BROAD_BUYING,
            entity_type=SignalEntityType.SECTOR,
            description="Broad buying participation across eligible sector companies.",
            metric_threshold=60.0,
            secondary_threshold=0.60,  # positive_ratio >= 0.60
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_SEC_BROAD_SELL",
            category=SignalCategory.SECTOR_BROAD_SELLING,
            entity_type=SignalEntityType.SECTOR,
            description="Broad selling participation across eligible sector companies.",
            metric_threshold=60.0,
            secondary_threshold=0.60,  # negative_ratio >= 0.60
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_SEC_BUY_STRENGTHENING",
            category=SignalCategory.SECTOR_BUYING_STRENGTHENING,
            entity_type=SignalEntityType.SECTOR,
            description="Sector net buying bias strengthened materially.",
            metric_threshold=55.0,
            change_threshold=10.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_SEC_SELL_STRENGTHENING",
            category=SignalCategory.SECTOR_SELLING_STRENGTHENING,
            entity_type=SignalEntityType.SECTOR,
            description="Sector net selling bias strengthened materially.",
            metric_threshold=55.0,
            change_threshold=10.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.LOW,
        ),
        SignalRuleDefinition(
            rule_id="RULE_SEC_CONCENTRATED",
            category=SignalCategory.SECTOR_CONCENTRATED_ACTIVITY,
            entity_type=SignalEntityType.SECTOR,
            description="Sector flow is heavily concentrated in a small number of companies.",
            metric_threshold=60.0,  # concentration_score >= 60
            min_evidence_confidence=45.0,
            base_severity=SignalSeverity.INFO,
        ),
        SignalRuleDefinition(
            rule_id="RULE_SEC_VS_MKT_CONFLICT",
            category=SignalCategory.SECTOR_VS_MARKET_CONFLICT,
            entity_type=SignalEntityType.SECTOR,
            description="Sector directional flow conflicts with overall market direction.",
            metric_threshold=1.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        # Market rules (6)
        SignalRuleDefinition(
            rule_id="RULE_MKT_BROAD_BUY",
            category=SignalCategory.MARKET_BROAD_BUYING,
            entity_type=SignalEntityType.MARKET,
            description="Broad buying participation across eligible market sectors.",
            metric_threshold=60.0,
            secondary_threshold=0.60,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.HIGH,
        ),
        SignalRuleDefinition(
            rule_id="RULE_MKT_BROAD_SELL",
            category=SignalCategory.MARKET_BROAD_SELLING,
            entity_type=SignalEntityType.MARKET,
            description="Broad selling participation across eligible market sectors.",
            metric_threshold=60.0,
            secondary_threshold=0.60,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.HIGH,
        ),
        SignalRuleDefinition(
            rule_id="RULE_MKT_DIR_SHIFT",
            category=SignalCategory.MARKET_DIRECTIONAL_SHIFT,
            entity_type=SignalEntityType.MARKET,
            description="Material shift in overall market net directional bias.",
            metric_threshold=15.0,
            change_threshold=20.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_MKT_ACTIVITY_SURGE",
            category=SignalCategory.MARKET_ACTIVITY_SURGE,
            entity_type=SignalEntityType.MARKET,
            description="Elevated market-wide activity intensity.",
            metric_threshold=70.0,
            min_evidence_confidence=50.0,
            base_severity=SignalSeverity.MEDIUM,
        ),
        SignalRuleDefinition(
            rule_id="RULE_MKT_LOW_CONF",
            category=SignalCategory.MARKET_LOW_CONFIDENCE,
            entity_type=SignalEntityType.MARKET,
            description="Market-wide evidence confidence or data coverage dropped below threshold.",
            metric_threshold=55.0,  # confidence < 55
            min_evidence_confidence=0.0,
            min_data_coverage=0.0,
            base_severity=SignalSeverity.HIGH,
        ),
        SignalRuleDefinition(
            rule_id="RULE_MKT_SEC_DISAGREE",
            category=SignalCategory.MARKET_SECTOR_DISAGREEMENT,
            entity_type=SignalEntityType.MARKET,
            description="Material directional disagreement across market sectors.",
            metric_threshold=1.0,
            min_evidence_confidence=45.0,
            base_severity=SignalSeverity.LOW,
        ),
    ]


class SignalRuleRegistry:
    """Manages versioned signal rules with quality floor protection."""

    def __init__(self, rules: list[SignalRuleDefinition] | None = None) -> None:
        self._rules: dict[SignalCategory, SignalRuleDefinition] = {}
        for r in rules or build_default_rules():
            self.register(r)

    def register(self, rule: SignalRuleDefinition) -> SignalRuleDefinition:
        if rule.category not in _LOW_CONF_CATEGORIES and rule.min_evidence_confidence < 25.0:
            raise ValueError("Rule configuration cannot weaken min_evidence_confidence below 25.0.")
        self._rules[rule.category] = rule
        return rule

    def get(self, category: SignalCategory) -> SignalRuleDefinition | None:
        return self._rules.get(category)

    def list_rules(self) -> list[SignalRuleDefinition]:
        return list(self._rules.values())
