"""PriorityWatchlistMonitor managing personal & shared watchlists without score mutation."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.core.exceptions import IFIException
from app.entitlements.enums import DataAccessScope
from app.surveillance.enums import SurveillanceDirection
from app.surveillance.schemas import (
    SurveillanceStockStateSchema,
    WatchlistCreateRequest,
    WatchlistItemCreateRequest,
    WatchlistItemSchema,
    WatchlistSchema,
)


class PriorityWatchlistMonitor:
    """User-isolated personal & permission-checked shared watchlists."""

    def __init__(self) -> None:
        self._watchlists: dict[UUID, WatchlistSchema] = {}

    def ensure_default_watchlist(self, *, owner_user_id: UUID) -> WatchlistSchema:
        for wl in self._watchlists.values():
            if wl.owner_user_id == owner_user_id and wl.access_scope == DataAccessScope.PERSONAL:
                return wl
        now = datetime.now(timezone.utc)
        wl = WatchlistSchema(
            id=uuid4(),
            owner_user_id=owner_user_id,
            name="Primary Institutional Watchlist",
            description="Priority surveillance monitoring list for institutional flow signals.",
            access_scope=DataAccessScope.PERSONAL,
            is_default=True,
            items=[],
            created_at=now,
            updated_at=now,
        )
        self._watchlists[wl.id] = wl
        return wl

    def create_watchlist(
        self,
        *,
        owner_user_id: UUID,
        req: WatchlistCreateRequest,
        is_admin: bool = False,
    ) -> WatchlistSchema:
        if req.access_scope == DataAccessScope.TEAM and not is_admin:
            raise IFIException(
                status_code=403,
                error_code="SHARED_WATCHLIST_FORBIDDEN",
                message="Only administrators can create shared team watchlists.",
            )
        clean_name = req.name.strip()
        for existing in self._watchlists.values():
            if existing.owner_user_id == owner_user_id and existing.name.lower() == clean_name.lower():
                raise IFIException(
                    status_code=409,
                    error_code="DUPLICATE_WATCHLIST",
                    message=f"Watchlist '{clean_name}' already exists.",
                )
        now = datetime.now(timezone.utc)
        wl = WatchlistSchema(
            id=uuid4(),
            owner_user_id=owner_user_id,
            name=clean_name,
            description=req.description,
            access_scope=req.access_scope,
            is_default=req.is_default,
            items=[],
            created_at=now,
            updated_at=now,
        )
        self._watchlists[wl.id] = wl
        return wl

    def list_watchlists(
        self,
        *,
        owner_user_id: UUID,
        allow_all: bool = False,
        states_by_instrument: dict[str, SurveillanceStockStateSchema] | None = None,
    ) -> list[WatchlistSchema]:
        self.ensure_default_watchlist(owner_user_id=owner_user_id)
        out: list[WatchlistSchema] = []
        for wl in self._watchlists.values():
            if allow_all or wl.owner_user_id == owner_user_id or wl.access_scope == DataAccessScope.TEAM:
                enriched = self._enrich_watchlist(wl, states_by_instrument or {})
                out.append(enriched)
        return sorted(out, key=lambda w: (not w.is_default, w.created_at))

    def get_watchlist(
        self,
        *,
        watchlist_id: UUID,
        owner_user_id: UUID,
        allow_all: bool = False,
    ) -> WatchlistSchema:
        wl = self._watchlists.get(watchlist_id)
        if wl is None:
            raise IFIException(status_code=404, error_code="WATCHLIST_NOT_FOUND", message="Watchlist not found.")
        if not allow_all and wl.owner_user_id != owner_user_id and wl.access_scope != DataAccessScope.TEAM:
            raise IFIException(status_code=404, error_code="WATCHLIST_NOT_FOUND", message="Watchlist not found.")
        return wl

    def add_item(
        self,
        *,
        watchlist_id: UUID,
        owner_user_id: UUID,
        req: WatchlistItemCreateRequest,
        is_admin: bool = False,
    ) -> tuple[WatchlistItemSchema, bool]:
        wl = self.get_watchlist(watchlist_id=watchlist_id, owner_user_id=owner_user_id, allow_all=is_admin)
        if wl.access_scope == DataAccessScope.TEAM and not is_admin and wl.owner_user_id != owner_user_id:
            raise IFIException(status_code=403, error_code="FORBIDDEN", message="Cannot modify shared watchlist.")
        if wl.owner_user_id != owner_user_id and not is_admin:
            raise IFIException(status_code=403, error_code="FORBIDDEN", message="Not watchlist owner.")

        symbol = req.symbol.strip().upper()
        exchange = req.exchange.strip().upper()
        market = req.market.strip().upper()
        instrument_key = (req.instrument_key or f"{exchange}:{symbol}").strip().upper()

        for existing in wl.items:
            if existing.instrument_key == instrument_key:
                existing.priority_level = req.priority_level
                if req.notes is not None:
                    existing.notes = req.notes
                wl.updated_at = datetime.now(timezone.utc)
                return existing, False

        item = WatchlistItemSchema(
            id=uuid4(),
            watchlist_id=wl.id,
            instrument_key=instrument_key,
            symbol=symbol,
            exchange=exchange,
            market=market,
            priority_level=req.priority_level,
            notes=req.notes,
            direction=SurveillanceDirection.UNKNOWN,
            created_at=datetime.now(timezone.utc),
        )
        wl.items.append(item)
        wl.updated_at = datetime.now(timezone.utc)
        return item, True

    def remove_item(
        self,
        *,
        watchlist_id: UUID,
        item_id: UUID,
        owner_user_id: UUID,
        is_admin: bool = False,
    ) -> WatchlistItemSchema:
        wl = self.get_watchlist(watchlist_id=watchlist_id, owner_user_id=owner_user_id, allow_all=is_admin)
        if wl.access_scope == DataAccessScope.TEAM and not is_admin and wl.owner_user_id != owner_user_id:
            raise IFIException(status_code=403, error_code="FORBIDDEN", message="Cannot modify shared watchlist.")
        if wl.owner_user_id != owner_user_id and not is_admin:
            raise IFIException(status_code=403, error_code="FORBIDDEN", message="Not watchlist owner.")

        for idx, item in enumerate(wl.items):
            if item.id == item_id:
                removed = wl.items.pop(idx)
                wl.updated_at = datetime.now(timezone.utc)
                return removed
        raise IFIException(status_code=404, error_code="WATCHLIST_ITEM_NOT_FOUND", message="Watchlist item not found.")

    def get_priority_instrument_keys(self, *, owner_user_id: UUID) -> set[str]:
        keys: set[str] = set()
        for wl in self._watchlists.values():
            if wl.owner_user_id == owner_user_id or wl.access_scope == DataAccessScope.TEAM:
                for item in wl.items:
                    keys.add(item.instrument_key)
        return keys

    def get_memberships_for_instrument(self, *, owner_user_id: UUID, instrument_key: str) -> list[str]:
        return [
            wl.name
            for wl in self._watchlists.values()
            if (wl.owner_user_id == owner_user_id or wl.access_scope == DataAccessScope.TEAM)
            and any(i.instrument_key == instrument_key for i in wl.items)
        ]

    @staticmethod
    def _enrich_watchlist(
        wl: WatchlistSchema,
        states_by_instrument: dict[str, SurveillanceStockStateSchema],
    ) -> WatchlistSchema:
        items_out: list[WatchlistItemSchema] = []
        for item in wl.items:
            st = states_by_instrument.get(item.instrument_key)
            if st is not None:
                items_out.append(
                    item.model_copy(
                        update={
                            "direction": st.direction,
                            "latest_activity_score": max(st.buying_score, st.selling_score),
                            "buying_score": st.buying_score,
                            "selling_score": st.selling_score,
                            "evidence_confidence": st.evidence_confidence,
                            "active_alert_count": st.active_alert_count,
                        }
                    )
                )
            else:
                items_out.append(item.model_copy())
        return wl.model_copy(update={"items": items_out})
