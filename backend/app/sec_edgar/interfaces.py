"""Agent-facing interfaces distinguishing SEC disclosure evidence classes."""

from abc import abstractmethod
from enum import Enum
from typing import Any

from app.agent_framework.base import BaseAgent


class InstitutionalEvidenceClass(str, Enum):
    """Distinguishes evidence sources consumed by InstitutionalFlowAgent."""

    LIVE_MARKET_INFERRED_FLOW = "live_market_inferred_flow"
    PERIODIC_13F_DISCLOSED_HOLDINGS = "periodic_13f_disclosed_holdings"
    BENEFICIAL_OWNERSHIP_13DG = "beneficial_ownership_13dg"
    FORM4_INSIDER_TRANSACTION = "form4_insider_transaction"


class SecDisclosureConsumer(BaseAgent):
    """Interface for future Institutional Flow, Data Quality, Regime, Supervisor, and Model Monitoring agents."""

    @abstractmethod
    async def on_sec_disclosure(
        self,
        *,
        evidence_class: InstitutionalEvidenceClass,
        cik: str,
        accession_number: str,
        payload: dict[str, Any],
    ) -> None:
        """Consume a validated SEC disclosure record without trading authority."""

