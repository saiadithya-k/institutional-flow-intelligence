"""Persistent Redis Streams consumer-group manager with pending recovery & safe retention."""

from datetime import datetime, timezone
from typing import Any

from redis.exceptions import ResponseError

from app.entitlements.enums import DataAccessScope, DataClassification
from app.events_backbone.schemas import ConsumerGroupInfo, StandardEventEnvelope


class RedisStreamConsumerManager:
    """Manages Redis Streams, consumer groups, XREADGROUP, XACK, XPENDING, XAUTOCLAIM, and safe trim."""

    def __init__(self, redis_client: Any) -> None:
        self.redis = redis_client
        self._consumers: dict[tuple[str, str, str], ConsumerGroupInfo] = {}

    @staticmethod
    def _enforce_stream_isolation(stream_name: str, envelope: StandardEventEnvelope) -> None:
        is_personal = (
            envelope.data_classification == DataClassification.PERSONAL_RESTRICTED
            or envelope.access_scope == DataAccessScope.PERSONAL
        )
        if is_personal and not stream_name.startswith("ifi:personal:"):
            raise ValueError(
                f"Refusing to publish PERSONAL_RESTRICTED event to shared stream '{stream_name}'."
            )
        if not is_personal and stream_name.startswith("ifi:personal:"):
            raise ValueError(
                f"Refusing to publish non-personal event to personal stream '{stream_name}'."
            )

    async def ensure_consumer_group(
        self,
        *,
        stream_name: str,
        group_name: str,
        start_id: str = "0",
    ) -> bool:
        """Create stream + consumer group idempotently, handling BUSYGROUP safely."""
        try:
            await self.redis.xgroup_create(
                name=stream_name,
                groupname=group_name,
                id=start_id,
                mkstream=True,
            )
            return True
        except ResponseError as exc:
            if "BUSYGROUP" in str(exc):
                return False
            raise

    def register_consumer(self, *, stream_name: str, group_name: str, consumer_name: str) -> ConsumerGroupInfo:
        key = (stream_name, group_name, consumer_name)
        info = self._consumers.get(key)
        if info is None:
            info = ConsumerGroupInfo(
                stream_name=stream_name,
                group_name=group_name,
                consumer_name=consumer_name,
            )
            self._consumers[key] = info
        else:
            info = info.model_copy(update={"last_active_at": datetime.now(timezone.utc)})
            self._consumers[key] = info
        return info

    async def publish(
        self,
        *,
        stream_name: str,
        envelope: StandardEventEnvelope,
    ) -> str:
        """Publish an event to Redis Streams without trimming pending/unread entries."""
        self._enforce_stream_isolation(stream_name, envelope)
        stream_id = await self.redis.xadd(
            stream_name,
            envelope.to_stream_fields(),
        )
        return str(stream_id)

    async def read_batch(
        self,
        *,
        stream_name: str,
        group_name: str,
        consumer_name: str,
        count: int = 10,
        block_ms: int = 100,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Read new messages for a consumer group via XREADGROUP."""
        self.register_consumer(
            stream_name=stream_name,
            group_name=group_name,
            consumer_name=consumer_name,
        )
        if stream_name.startswith("ifi:personal:") and not group_name.startswith("personal_"):
            raise ValueError("Shared consumer group cannot read from personal stream.")
        if not stream_name.startswith("ifi:personal:") and group_name.startswith("personal_"):
            raise ValueError("Personal consumer group isolated from shared stream.")

        resp = await self.redis.xreadgroup(
            groupname=group_name,
            consumername=consumer_name,
            streams={stream_name: ">"},
            count=count,
            block=block_ms,
        )
        if not resp:
            return []
        entries: list[tuple[str, dict[str, Any]]] = []
        for _stream, msgs in resp:
            for msg_id, fields in msgs:
                entries.append((str(msg_id), dict(fields)))
        return entries

    async def acknowledge(
        self,
        *,
        stream_name: str,
        group_name: str,
        stream_id: str | list[str],
        consumer_name: str | None = None,
    ) -> int:
        """Explicitly XACK one or more messages after durable processing and persistence."""
        ids = [stream_id] if isinstance(stream_id, str) else stream_id
        acked = await self.redis.xack(stream_name, group_name, *ids)
        if consumer_name:
            key = (stream_name, group_name, consumer_name)
            if key in self._consumers:
                c = self._consumers[key]
                self._consumers[key] = c.model_copy(
                    update={
                        "acknowledged_count": c.acknowledged_count + int(acked),
                        "last_active_at": datetime.now(timezone.utc),
                    }
                )
        return int(acked)

    async def inspect_pending(self, *, stream_name: str, group_name: str) -> dict[str, Any]:
        """Inspect XPENDING summary and detailed entries."""
        summary = await self.redis.xpending(stream_name, group_name)
        pending_count = int(summary.get("pending", 0)) if isinstance(summary, dict) else 0
        details = []
        if pending_count > 0:
            raw_details = await self.redis.xpending_range(
                name=stream_name,
                groupname=group_name,
                min="-",
                max="+",
                count=min(100, pending_count),
            )
            for item in raw_details:
                details.append(
                    {
                        "message_id": str(item.get("message_id")),
                        "consumer": item.get("consumer"),
                        "time_since_delivered_ms": int(item.get("time_since_delivered", 0)),
                        "times_delivered": int(item.get("times_delivered", 1)),
                    }
                )
        return {
            "stream_name": stream_name,
            "group_name": group_name,
            "pending_count": pending_count,
            "details": details,
        }

    async def claim_abandoned_pending(
        self,
        *,
        stream_name: str,
        group_name: str,
        consumer_name: str,
        min_idle_ms: int = 5000,
        count: int = 10,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Recover abandoned pending messages via XAUTOCLAIM without stealing active ones."""
        self.register_consumer(
            stream_name=stream_name,
            group_name=group_name,
            consumer_name=consumer_name,
        )
        res = await self.redis.xautoclaim(
            name=stream_name,
            groupname=group_name,
            consumername=consumer_name,
            min_idle_time=min_idle_ms,
            start_id="0-0",
            count=count,
        )
        # redis-py xautoclaim returns (next_start_id, [(msg_id, fields), ...], deleted_ids)
        msgs = res[1] if isinstance(res, (list, tuple)) and len(res) >= 2 else []
        return [(str(mid), dict(fields)) for mid, fields in msgs if fields]

    async def safe_trim_stream(
        self,
        *,
        stream_name: str,
        group_name: str,
        max_len: int,
    ) -> dict[str, Any]:
        """Trim stream ONLY when zero pending messages exist for the consumer group."""
        pend = await self.inspect_pending(stream_name=stream_name, group_name=group_name)
        if pend["pending_count"] > 0:
            return {
                "trimmed": False,
                "reason": f"Refused trim: {pend['pending_count']} pending message(s) remain unacknowledged.",
                "pending_count": pend["pending_count"],
            }
        trimmed = await self.redis.xtrim(stream_name, maxlen=max_len, approximate=False)
        return {"trimmed": True, "removed_count": int(trimmed), "pending_count": 0}

    async def trim_acknowledged(self, *, stream_name: str) -> int:
        """Delete entries that every consumer group has finished with. Unread and pending ones stay."""

        def order(entry_id: str) -> tuple[int, int]:
            ms, _, seq = entry_id.partition("-")
            return int(ms), int(seq or 0)

        needed: list[str] = []
        for group in await self.redis.xinfo_groups(stream_name):
            pending = await self.redis.xpending(stream_name, group["name"])
            needed.append(str(pending["min"] if pending.get("pending") else group["last-delivered-id"]))
        if not needed:
            return 0
        return int(await self.redis.xtrim(stream_name, minid=min(needed, key=order), approximate=True))

    async def get_stream_stats(self, *, stream_name: str, group_name: str | None = None) -> dict[str, Any]:
        length = int(await self.redis.xlen(stream_name))
        pend_cnt = 0
        if group_name:
            try:
                p = await self.inspect_pending(stream_name=stream_name, group_name=group_name)
                pend_cnt = p["pending_count"]
            except ResponseError:
                pend_cnt = 0
        return {"stream_name": stream_name, "length": length, "pending_count": pend_cnt}

    def list_consumers(self) -> list[ConsumerGroupInfo]:
        return list(self._consumers.values())
