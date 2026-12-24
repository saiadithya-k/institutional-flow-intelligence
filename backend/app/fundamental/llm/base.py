"""Provider-independent BaseLocalLLMProvider interface."""

from abc import ABC, abstractmethod

from app.fundamental.llm.schemas import LLMHealthStatus


class BaseLocalLLMProvider(ABC):
    """Abstract interface for zero-cost local model runtimes."""

    @property
    @abstractmethod
    def provider_code(self) -> str:
        """Unique lowercase local provider identifier (e.g. 'ollama', 'local_stub')."""

    @abstractmethod
    async def health_check(self) -> LLMHealthStatus:
        """Check local runtime availability without downloading models."""

    @abstractmethod
    async def generate_raw(
        self,
        *,
        prompt: str,
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        """Execute local inference and return raw response text."""
