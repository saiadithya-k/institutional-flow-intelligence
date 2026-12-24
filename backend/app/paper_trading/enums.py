"""Enumerations for M3.6 Paper Execution & Portfolio Accounting Engine."""

from enum import Enum


class PaperOrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_LOSS = "STOP_LOSS"


class PaperOrderStatus(str, Enum):
    CREATED = "CREATED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PENDING_TRIGGER = "PENDING_TRIGGER"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"


class LedgerEntryType(str, Enum):
    ACCOUNT_INIT = "ACCOUNT_INIT"
    BUY_FILL = "BUY_FILL"
    SELL_FILL = "SELL_FILL"
