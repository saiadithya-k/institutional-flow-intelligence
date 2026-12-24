"""Event envelope schema & version validator (backwards-compatible with AgentEvent)."""

from datetime import datetime, timezone
import json
from typing import Any

from app.entitlements.enums import DataAccessScope, DataClassification
from app.events_backbone.schemas import StandardEventEnvelope

SUPPORTED_EVENT_MAJOR_VERSIONS: set[int] = {1}


class InvalidEnvelopeError(ValueError):
    """Permanent error raised when an event envelope is malformed or unsupported."""


def validate_and_parse_envelope(raw_fields: dict[str, Any]) -> StandardEventEnvelope:
    """Validate Redis Stream fields into a StandardEventEnvelope without silent reinterpretation."""
    if not raw_fields:
        raise InvalidEnvelopeError("Empty event envelope.")

    # Support both AgentEvent fields (schema_version, source_agent_id, timestamp) and StandardEventEnvelope
    event_id = raw_fields.get("event_id")
    event_type = raw_fields.get("event_type")
    version = raw_fields.get("event_version") or raw_fields.get("schema_version") or "1.0.0"
    producer = raw_fields.get("producer") or raw_fields.get("source_agent_id")

    if not event_id or not event_type or not producer:
        raise InvalidEnvelopeError("Missing required envelope fields (event_id, event_type, producer).")

    try:
        major = int(str(version).split(".")[0])
    except (ValueError, IndexError) as exc:
        raise InvalidEnvelopeError(f"Malformed event_version '{version}'.") from exc

    if major not in SUPPORTED_EVENT_MAJOR_VERSIONS:
        raise InvalidEnvelopeError(
            f"Unsupported event_version '{version}'; supported major versions: {sorted(SUPPORTED_EVENT_MAJOR_VERSIONS)}."
        )

    payload_raw = raw_fields.get("payload", {})
    if isinstance(payload_raw, str):
        try:
            payload = json.loads(payload_raw)
        except json.JSONDecodeError as exc:
            raise InvalidEnvelopeError(f"Invalid JSON payload: {exc}") from exc
    elif isinstance(payload_raw, dict):
        payload = payload_raw
    else:
        raise InvalidEnvelopeError("Payload must be JSON string or dict.")

    cls_raw = raw_fields.get("data_classification") or payload.get("data_classification") or "LICENSED_RESTRICTED"
    try:
        data_cls = DataClassification(cls_raw)
    except ValueError as exc:
        raise InvalidEnvelopeError(f"Invalid data_classification '{cls_raw}'.") from exc

    scope_raw = raw_fields.get("access_scope") or (
        DataAccessScope.PERSONAL.value if data_cls == DataClassification.PERSONAL_RESTRICTED else DataAccessScope.TEAM.value
    )
    try:
        scope = DataAccessScope(scope_raw)
    except ValueError as exc:
        raise InvalidEnvelopeError(f"Invalid access_scope '{scope_raw}'.") from exc

    occ_raw = raw_fields.get("occurred_at") or raw_fields.get("timestamp")
    occurred_at = (
        datetime.fromisoformat(occ_raw)
        if isinstance(occ_raw, str) and occ_raw
        else (occ_raw if isinstance(occ_raw, datetime) else datetime.now(timezone.utc))
    )

    inst_raw = raw_fields.get("instrument_id")
    inst_id = int(inst_raw) if inst_raw not in (None, "") else None

    return StandardEventEnvelope(
        event_id=str(event_id),
        event_type=str(event_type),
        event_version=str(version),
        occurred_at=occurred_at,
        correlation_id=str(raw_fields.get("correlation_id") or event_id),
        causation_id=raw_fields.get("causation_id") or None,
        producer=str(producer),
        market=raw_fields.get("market") or payload.get("market") or None,
        instrument_id=inst_id,
        provider_code=raw_fields.get("provider_code") or payload.get("provider_code") or str(producer),
        data_classification=data_cls,
        access_scope=scope,
        idempotency_key=raw_fields.get("idempotency_key") or None,
        payload=payload,
    )
