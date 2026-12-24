"""Agent-facing macroeconomic consumption interfaces (M3+ regime, prediction, risk, supervisor)."""

from abc import abstractmethod
from datetime import date

from app.agent_framework.base import BaseAgent
from app.macro.derived import DerivedMetricPoint
from app.macro.schemas import MacroObservationResponse


class MacroContextConsumer(BaseAgent):
    """Interface for future agents consuming validated macro observations & derived metrics.

    Intended for Market Regime, Price Prediction, Risk Management, and Supervisor agents.
    """

    @abstractmethod
    async def on_macro_context(
        self,
        *,
        as_of_date: date,
        observations: dict[str, MacroObservationResponse],
        derived_metrics: dict[str, list[DerivedMetricPoint]],
    ) -> None:
        """Consume validated macroeconomic context without trading authority."""

