"""M2.3.8 Institutional Flow Signal & Alert Engine package."""

from app.market_data.signals.deduplication import (
    AlertDeduplicationAndCooldown,
    compute_signal_fingerprint,
)
from app.market_data.signals.engine import InstitutionalFlowSignalEngine
from app.market_data.signals.enums import (
    NotificationStatus,
    SignalCategory,
    SignalDirection,
    SignalEntityType,
    SignalLifecycleStatus,
    SignalSeverity,
)
from app.market_data.signals.lifecycle import SignalLifecycleManager
from app.market_data.signals.models import (
    MarketFlowAlertDeliveryLog,
    MarketFlowSignal,
    MarketFlowSignalHistory,
    MarketFlowSignalRule,
    PersonalFlowSignal,
    PersonalFlowSignalHistory,
)
from app.market_data.signals.rules import SignalRuleRegistry, build_default_rules
from app.market_data.signals.schemas import (
    AlertDeliveryRecord,
    FlowSignalRecord,
    SignalEvaluationInput,
    SignalHistoryEntry,
    SignalMetrics,
    SignalRuleDefinition,
)
from app.market_data.signals.service import InstitutionalFlowSignalService
from app.market_data.signals.severity import compute_signal_severity

__all__ = [
    "AlertDeduplicationAndCooldown",
    "AlertDeliveryRecord",
    "FlowSignalRecord",
    "InstitutionalFlowSignalEngine",
    "InstitutionalFlowSignalService",
    "MarketFlowAlertDeliveryLog",
    "MarketFlowSignal",
    "MarketFlowSignalHistory",
    "MarketFlowSignalRule",
    "NotificationStatus",
    "PersonalFlowSignal",
    "PersonalFlowSignalHistory",
    "SignalCategory",
    "SignalDirection",
    "SignalEntityType",
    "SignalEvaluationInput",
    "SignalHistoryEntry",
    "SignalLifecycleManager",
    "SignalLifecycleStatus",
    "SignalMetrics",
    "SignalRuleDefinition",
    "SignalRuleRegistry",
    "SignalSeverity",
    "build_default_rules",
    "compute_signal_fingerprint",
    "compute_signal_severity",
]
