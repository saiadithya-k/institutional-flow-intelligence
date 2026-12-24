"""Enumerations for M3.6 Deterministic Risk Management Engine."""

from enum import Enum


class RiskDecisionStatus(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REQUIRES_REVIEW = "REQUIRES_REVIEW"


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
