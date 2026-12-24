# M3.3 — Evidence Intelligence & Zero-Cost Local AI Gateway

## 1. Overview
Milestone **M3.3** introduces two foundational subsystems under `backend/app/fundamental/`:
1. **Evidence Intelligence (`backend/app/fundamental/evidence/`)**: Safe, pure-Python document ingestion, SHA-256 content hashing, duplicate detection, version tracking, HTML/PDF/plain-text extraction, structured evidence extraction with page/section provenance, and multi-source conflict/restatement reconciliation (`EvidenceVerificationEngine`) that never silently overwrites verified financial facts.
2. **Zero-Cost Local AI Gateway (`backend/app/fundamental/llm/`)**: Provider-independent local-only LLM gateway (`LocalAIGatewayService`, `OllamaLocalProvider`, `LocalMockProvider`, `LocalLLMRegistry`) enforcing `localhost`/`127.0.0.1`/`::1` endpoints only, prompt-injection detection and untrusted-document framing, strict JSON schema validation, timeouts, bounded retries, and input/output audit logging.

---

## 2. Supported Formats & Limitations
- **Supported Formats:** `HTML` (stdlib `html.parser` stripping `<script>`, `<style>`, `<iframe>`, `<object>`, `<embed>`, `<noscript>`), `PDF` (pure-Python `zlib` stream + `Tj`/`TJ` text operator parser; no JavaScript/macro execution), and `PLAIN_TEXT`.
- **Known Limitations:** Image-only/scanned PDFs without embedded text streams require an OCR layer (not included in M3.3); local Ollama inference requires a running local Ollama daemon (`http://127.0.0.1:11434`) with a pre-pulled model (no automatic model downloads).

---

## 3. Local Model Configuration & Operational Requirements
- `LocalLLMConfig`: `provider_name="ollama"`, `base_url="http://127.0.0.1:11434"`, `model_name="llama3.2:3b"`, `timeout_seconds=15.0`, `max_retries=1`, `max_input_tokens=4096`, `prompt_version="1.0.0"`.
- `enforce_local_only_url` raises `ExternalLLMForbiddenError` for any non-local host (blocking `api.anthropic.com`, `api.openai.com`, or any cloud endpoint).
- Future Claude integration is documented as a possible future extension only and is **not** implemented or invoked in M3.3.

---

## 4. Events & APIs
- **Events (`ifi:stream:fundamental.events` / `ifi:personal:fundamental.events`):**
  - `fundamental.document.received`
  - `fundamental.document.extracted`
  - `fundamental.evidence.verified`
  - `fundamental.evidence.disputed`
  - `fundamental.evidence.failed`
- **API Endpoints (`/api/v1/fundamentals/`):**
  - `GET /api/v1/fundamentals/llm/health`
  - `GET /api/v1/fundamentals/evidence/summary`
