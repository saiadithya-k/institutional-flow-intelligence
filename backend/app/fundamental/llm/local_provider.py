"""Offline deterministic local provider for testing and fallback health checks."""

import json
from typing import Callable

from app.fundamental.llm.base import BaseLocalLLMProvider
from app.fundamental.llm.schemas import LLMHealthStatus


class LocalMockProvider(BaseLocalLLMProvider):
    """In-process zero-cost local provider for deterministic unit/integration testing."""

    def __init__(
        self,
        *,
        provider_code: str = "local_mock",
        model_name: str = "deterministic-local-v1",
        responder: Callable[[str], str] | None = None,
        available: bool = True,
    ) -> None:
        self._code = provider_code
        self.model_name = model_name
        self._responder = responder or (
            lambda _prompt: json.dumps({"summary": "Local deterministic response", "confidence": 0.5})
        )
        self._available = available

    @property
    def provider_code(self) -> str:
        return self._code

    async def health_check(self) -> LLMHealthStatus:
        return LLMHealthStatus(
            provider_code=self._code,
            model_name=self.model_name,
            available=self._available,
            message="In-process local provider ready." if self._available else "Unavailable.",
        )

    async def generate_raw(
        self,
        *,
        prompt: str,
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        if not self._available:
            raise RuntimeError("Local provider is unavailable.")
        return self._responder(prompt)
