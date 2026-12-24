"""Stage registry and explicit retryable vs. permanent stage exceptions."""

from collections.abc import Awaitable, Callable
from typing import Any

from app.market_data.orchestration.enums import PipelineStageName
from app.market_data.orchestration.schemas import PipelineExecutionContext

StageHandler = Callable[
    [PipelineExecutionContext, dict[str, Any]],
    Awaitable[dict[str, Any]] | dict[str, Any],
]


class RetryableStageError(Exception):
    """Transient failure eligible for safe stage resume (e.g., temporary timeout)."""


class PermanentStageError(Exception):
    """Non-retryable validation, schema, or entitlement failure."""


class StageNotApplicable(Exception):
    """The stage has nothing to do for this event. Later stages are skipped too; this is no failure."""


class StageRegistry:
    """Maps PipelineStageName to async/sync execution handlers."""

    def __init__(self) -> None:
        self._handlers: dict[PipelineStageName, StageHandler] = {}

    def register(self, stage_name: PipelineStageName, handler: StageHandler) -> None:
        self._handlers[stage_name] = handler

    def get(self, stage_name: PipelineStageName) -> StageHandler | None:
        return self._handlers.get(stage_name)

    def registered_stages(self) -> list[PipelineStageName]:
        return list(self._handlers.keys())
