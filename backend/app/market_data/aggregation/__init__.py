"""M2.3.6 Sector & Market Aggregation Engine package."""

from app.market_data.aggregation.breadth import (
    classify_entity_direction,
    compute_breadth_metrics,
)
from app.market_data.aggregation.classification import (
    SectorClassificationRegistry,
    UNCLASSIFIED_SECTOR_ID,
    UNCLASSIFIED_SECTOR_NAME,
)
from app.market_data.aggregation.concentration import compute_concentration_and_dispersion
from app.market_data.aggregation.engine import SectorMarketAggregationEngine
from app.market_data.aggregation.enums import (
    AggregationStatus,
    BreadthClassification,
    EntityDirection,
    ExclusionReason,
    WeightingMode,
)
from app.market_data.aggregation.explanations import (
    build_market_explanation,
    build_sector_explanation,
)
from app.market_data.aggregation.market_aggregation import aggregate_market
from app.market_data.aggregation.models import (
    MarketAggregationHistory,
    MarketMarketAggregation,
    MarketSectorAggregation,
    MarketSectorClassification,
    PersonalMarketAggregation,
    PersonalSectorAggregation,
)
from app.market_data.aggregation.quality import filter_eligible_company_inputs
from app.market_data.aggregation.schemas import (
    AggregationConfig,
    AggregationMetrics,
    BreadthMetrics,
    CompanyFlowInput,
    ConcentrationMetrics,
    ContributorSummary,
    ExcludedObservation,
    MarketAggregationResult,
    SectorAggregationResult,
    SectorClassificationRecord,
    TimeframeAggregationSummary,
)
from app.market_data.aggregation.sector_aggregation import aggregate_sector
from app.market_data.aggregation.service import SectorMarketAggregationService
from app.market_data.aggregation.timeframe_aggregation import aggregate_timeframe_confirmations
from app.market_data.aggregation.weighting import compute_capped_weights

__all__ = [
    "AggregationConfig",
    "AggregationMetrics",
    "AggregationStatus",
    "BreadthClassification",
    "BreadthMetrics",
    "CompanyFlowInput",
    "ConcentrationMetrics",
    "ContributorSummary",
    "EntityDirection",
    "ExcludedObservation",
    "ExclusionReason",
    "MarketAggregationHistory",
    "MarketAggregationResult",
    "MarketMarketAggregation",
    "MarketSectorAggregation",
    "MarketSectorClassification",
    "PersonalMarketAggregation",
    "PersonalSectorAggregation",
    "SectorAggregationResult",
    "SectorClassificationRecord",
    "SectorClassificationRegistry",
    "SectorMarketAggregationEngine",
    "SectorMarketAggregationService",
    "TimeframeAggregationSummary",
    "UNCLASSIFIED_SECTOR_ID",
    "UNCLASSIFIED_SECTOR_NAME",
    "WeightingMode",
    "aggregate_market",
    "aggregate_sector",
    "aggregate_timeframe_confirmations",
    "build_market_explanation",
    "build_sector_explanation",
    "classify_entity_direction",
    "compute_breadth_metrics",
    "compute_capped_weights",
    "compute_concentration_and_dispersion",
    "filter_eligible_company_inputs",
]
