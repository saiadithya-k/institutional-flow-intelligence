"""Canonical M2.4.1 Intelligence Pipeline DAG definition."""

from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.schemas import PipelineDefinition, StageDefinition


def build_default_pipeline_definition() -> PipelineDefinition:
    """Return the versioned 10-stage M2.3 intelligence pipeline DAG."""
    return PipelineDefinition(
        pipeline_name="ifi_intelligence_pipeline",
        version="2.4.1",
        stages=[
            StageDefinition(
                stage_name=PipelineStageName.INGESTION_EVENT,
                depends_on=[],
                requires_trade_level_capability=False,
                is_critical_for_completion=True,
                description="Normalize and validate incoming provider ingestion event.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.DATA_QUALITY,
                depends_on=[PipelineStageName.INGESTION_EVENT],
                requires_trade_level_capability=False,
                is_critical_for_completion=True,
                description="Run M2.2.8 data quality validation.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.TRADE_CLASSIFICATION,
                depends_on=[PipelineStageName.DATA_QUALITY],
                requires_trade_level_capability=True,
                description="Run M2.3.1 trade-flow aggressor classification where supported.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.ORDER_FLOW_ANALYTICS,
                depends_on=[PipelineStageName.TRADE_CLASSIFICATION],
                requires_trade_level_capability=True,
                description="Run M2.3.2 volume & order-flow analytics.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.INSTITUTIONAL_DETECTION,
                depends_on=[PipelineStageName.ORDER_FLOW_ANALYTICS],
                requires_trade_level_capability=True,
                description="Run M2.3.3 institutional activity detection.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.FLOW_STRENGTH_SCORING,
                depends_on=[
                    PipelineStageName.ORDER_FLOW_ANALYTICS,
                    PipelineStageName.INSTITUTIONAL_DETECTION,
                ],
                requires_trade_level_capability=True,
                description="Run M2.3.4 flow strength scoring.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION,
                depends_on=[PipelineStageName.FLOW_STRENGTH_SCORING],
                requires_trade_level_capability=True,
                description="Run M2.3.5 multi-timeframe confirmation.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.SECTOR_MARKET_AGGREGATION,
                depends_on=[
                    PipelineStageName.FLOW_STRENGTH_SCORING,
                    PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION,
                ],
                requires_trade_level_capability=True,
                description="Run M2.3.6 sector & market aggregation.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.LEADERBOARD_RANKING,
                depends_on=[
                    PipelineStageName.FLOW_STRENGTH_SCORING,
                    PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION,
                    PipelineStageName.SECTOR_MARKET_AGGREGATION,
                ],
                requires_trade_level_capability=True,
                description="Run M2.3.7 leaderboard & ranking engine.",
            ),
            StageDefinition(
                stage_name=PipelineStageName.SIGNAL_GENERATION,
                depends_on=[
                    PipelineStageName.FLOW_STRENGTH_SCORING,
                    PipelineStageName.MULTI_TIMEFRAME_CONFIRMATION,
                    PipelineStageName.SECTOR_MARKET_AGGREGATION,
                    PipelineStageName.LEADERBOARD_RANKING,
                ],
                requires_trade_level_capability=True,
                description="Run M2.3.8 signal & alert generation.",
            ),
        ],
    )
