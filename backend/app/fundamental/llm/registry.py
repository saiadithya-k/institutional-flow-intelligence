"""Registry for zero-cost local LLM runtime providers."""

from app.fundamental.llm.base import BaseLocalLLMProvider


class LocalLLMRegistry:
    """Manages registered local LLM providers (strictly local-only in M3.3)."""

    def __init__(self) -> None:
        self._providers: dict[str, BaseLocalLLMProvider] = {}
        self._default_code: str | None = None

    def register(self, provider: BaseLocalLLMProvider, *, default: bool = False) -> None:
        code = provider.provider_code.strip().lower()
        self._providers[code] = provider
        if default or self._default_code is None:
            self._default_code = code

    def get(self, provider_code: str | None = None) -> BaseLocalLLMProvider | None:
        key = (provider_code or self._default_code or "").strip().lower()
        return self._providers.get(key)

    def list_codes(self) -> list[str]:
        return sorted(self._providers.keys())
