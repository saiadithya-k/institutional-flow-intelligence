"""LocalAIGatewayService coordinating safety, retries, timeouts, validation, and auditing."""

import asyncio
import time

from app.fundamental.llm.ollama_provider import OllamaLocalProvider
from app.fundamental.llm.registry import LocalLLMRegistry
from app.fundamental.llm.safety import (
    build_safe_prompt,
    validate_json_output,
)
from app.fundamental.llm.schemas import (
    LLMAuditEntry,
    LLMHealthStatus,
    LLMRequest,
    LLMResponse,
    LocalLLMConfig,
)


class LocalAIGatewayService:
    """Zero-cost local-only AI gateway with strict output validation & audit logging."""

    def __init__(
        self,
        *,
        config: LocalLLMConfig | None = None,
        registry: LocalLLMRegistry | None = None,
    ) -> None:
        self.config = config or LocalLLMConfig()
        self.registry = registry or LocalLLMRegistry()
        if not self.registry.list_codes():
            self.registry.register(
                OllamaLocalProvider(
                    base_url=self.config.base_url,
                    model_name=self.config.model_name,
                ),
                default=True,
            )
        self.audit_log: list[LLMAuditEntry] = []

    async def health_check(self, provider_code: str | None = None) -> LLMHealthStatus:
        prov = self.registry.get(provider_code or self.config.provider_name)
        if prov is None:
            return LLMHealthStatus(
                provider_code=provider_code or self.config.provider_name,
                model_name=self.config.model_name,
                available=False,
                message="Requested local LLM provider is not registered.",
            )
        return await prov.health_check()

    async def generate_structured(
        self,
        request: LLMRequest,
        *,
        provider_code: str | None = None,
        model_name: str | None = None,
    ) -> LLMResponse:
        target_code = provider_code or self.config.provider_name
        target_model = model_name or self.config.model_name
        prov = self.registry.get(target_code)
        if prov is None:
            resp = LLMResponse(
                request_id=request.request_id,
                provider_code=target_code,
                model_name=target_model,
                prompt_version=request.prompt_version,
                success=False,
                error_message=f"Local provider '{target_code}' is not registered; no external fallback permitted.",
            )
            self._record_audit(request, resp)
            return resp

        max_chars = min(request.max_input_tokens, self.config.max_input_tokens) * 4
        safe_prompt, injection_detected = build_safe_prompt(
            system_instruction=request.system_instruction,
            document_text=request.document_text,
            max_chars=max_chars,
        )

        t0 = time.perf_counter()
        last_err: str | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                raw = await asyncio.wait_for(
                    prov.generate_raw(
                        prompt=safe_prompt,
                        model_name=target_model,
                        timeout_seconds=self.config.timeout_seconds,
                    ),
                    timeout=self.config.timeout_seconds,
                )
                parsed = validate_json_output(raw, required_keys=request.required_keys)
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                resp = LLMResponse(
                    request_id=request.request_id,
                    provider_code=prov.provider_code,
                    model_name=target_model,
                    prompt_version=request.prompt_version,
                    success=True,
                    parsed_json=parsed,
                    injection_detected=injection_detected,
                    latency_ms=latency_ms,
                )
                self._record_audit(request, resp)
                return resp
            except TimeoutError:
                last_err = f"Local LLM timed out after {self.config.timeout_seconds}s."
            except Exception as exc:
                last_err = str(exc)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        resp = LLMResponse(
            request_id=request.request_id,
            provider_code=prov.provider_code,
            model_name=target_model,
            prompt_version=request.prompt_version,
            success=False,
            injection_detected=injection_detected,
            error_message=last_err,
            latency_ms=latency_ms,
        )
        self._record_audit(request, resp)
        return resp

    def _record_audit(self, req: LLMRequest, resp: LLMResponse) -> None:
        self.audit_log.append(
            LLMAuditEntry(
                request_id=req.request_id,
                provider_code=resp.provider_code,
                model_name=resp.model_name,
                prompt_version=resp.prompt_version,
                success=resp.success,
                injection_detected=resp.injection_detected,
                input_char_count=len(req.document_text),
                output_keys=sorted(resp.parsed_json.keys()) if resp.parsed_json else [],
                error_message=resp.error_message,
            )
        )
