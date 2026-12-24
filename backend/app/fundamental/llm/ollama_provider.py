"""Local Ollama runtime provider (localhost-only, zero auto-downloads)."""

import httpx

from app.fundamental.llm.base import BaseLocalLLMProvider
from app.fundamental.llm.safety import enforce_local_only_url
from app.fundamental.llm.schemas import LLMHealthStatus


class OllamaLocalProvider(BaseLocalLLMProvider):
    """Connects only to a local Ollama HTTP daemon (never external/paid APIs)."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        model_name: str = "llama3.2:3b",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = enforce_local_only_url(base_url)
        self.model_name = model_name
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient()

    @property
    def provider_code(self) -> str:
        return "ollama"

    async def health_check(self) -> LLMHealthStatus:
        try:
            resp = await self.client.get(f"{self.base_url}/api/tags", timeout=3.0)
            if resp.status_code == 200:
                return LLMHealthStatus(
                    provider_code=self.provider_code,
                    model_name=self.model_name,
                    available=True,
                    message="Local Ollama runtime reachable.",
                )
            return LLMHealthStatus(
                provider_code=self.provider_code,
                model_name=self.model_name,
                available=False,
                message=f"Ollama returned HTTP {resp.status_code}.",
            )
        except Exception as exc:
            return LLMHealthStatus(
                provider_code=self.provider_code,
                model_name=self.model_name,
                available=False,
                message=f"Local Ollama runtime unavailable: {exc}",
            )

    async def generate_raw(
        self,
        *,
        prompt: str,
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        enforce_local_only_url(self.base_url)
        resp = await self.client.post(
            f"{self.base_url}/api/generate",
            json={
                "model": model_name,
                "prompt": prompt,
                "format": "json",
                "stream": False,
            },
            timeout=timeout_seconds,
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data.get("response", ""))
