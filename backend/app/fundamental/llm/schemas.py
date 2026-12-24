"""Pydantic v2 contracts for M3.3 Zero-Cost Local AI Gateway."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class LocalLLMConfig(BaseModel):
    provider_name: str = "ollama"
    base_url: str = "http://127.0.0.1:11434"
    model_name: str = "llama3.2:3b"
    timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)
    max_retries: int = Field(default=1, ge=0, le=5)
    max_input_tokens: int = Field(default=4096, ge=128, le=32768)
    max_output_tokens: int = Field(default=1024, ge=64, le=8192)
    prompt_version: str = "1.0.0"


class LLMHealthStatus(BaseModel):
    provider_code: str
    model_name: str
    available: bool
    is_local_only: bool = True
    message: str
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LLMRequest(BaseModel):
    request_id: UUID = Field(default_factory=uuid4)
    system_instruction: str
    document_text: str
    prompt_version: str = "1.0.0"
    required_keys: list[str] = Field(default_factory=list)
    max_input_tokens: int = Field(default=4096, ge=128, le=32768)


class LLMResponse(BaseModel):
    request_id: UUID
    provider_code: str
    model_name: str
    prompt_version: str
    success: bool
    parsed_json: dict[str, Any] | None = None
    injection_detected: bool = False
    error_message: str | None = None
    latency_ms: float = 0.0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LLMAuditEntry(BaseModel):
    audit_id: UUID = Field(default_factory=uuid4)
    request_id: UUID
    provider_code: str
    model_name: str
    prompt_version: str
    success: bool
    injection_detected: bool
    input_char_count: int
    output_keys: list[str] = Field(default_factory=list)
    error_message: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
