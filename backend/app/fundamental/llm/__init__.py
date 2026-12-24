"""M3.3 Zero-Cost Local AI Gateway package."""

from app.fundamental.llm.base import BaseLocalLLMProvider
from app.fundamental.llm.local_provider import LocalMockProvider
from app.fundamental.llm.ollama_provider import OllamaLocalProvider
from app.fundamental.llm.registry import LocalLLMRegistry
from app.fundamental.llm.safety import (
    ExternalLLMForbiddenError,
    build_safe_prompt,
    detect_prompt_injection,
    enforce_local_only_url,
    validate_json_output,
)
from app.fundamental.llm.schemas import (
    LLMAuditEntry,
    LLMHealthStatus,
    LLMRequest,
    LLMResponse,
    LocalLLMConfig,
)
from app.fundamental.llm.service import LocalAIGatewayService

__all__ = [
    "BaseLocalLLMProvider",
    "ExternalLLMForbiddenError",
    "LLMAuditEntry",
    "LLMHealthStatus",
    "LLMRequest",
    "LLMResponse",
    "LocalAIGatewayService",
    "LocalLLMConfig",
    "LocalLLMRegistry",
    "LocalMockProvider",
    "OllamaLocalProvider",
    "build_safe_prompt",
    "detect_prompt_injection",
    "enforce_local_only_url",
    "validate_json_output",
]
