"""Runs terminal commands, keeps each user's layout, and checks price alerts."""

from collections.abc import Callable
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import IFIException
from app.global_terminal.company import Companies
from app.global_terminal.markets import Markets, Row, clean_symbol
from app.global_terminal.models import GlobalPriceAlert, GlobalTerminalLayout
from app.global_terminal.panels import Ask, Panels, parse_command
from app.global_terminal.sources import SourceClient, SourceError

logger = logging.getLogger(__name__)

DEFAULT_WATCH = ["NIFTY", "SENSEX", "SP500", "GOLD", "BTC", "USDINR"]
DEFAULT_COMMANDS = ["WEI", "NIFTY GP", "FXC", "ECO"]
MAX_ALERTS = 50


def _bad(message: str, status: int = 400) -> IFIException:
    return IFIException(status_code=status, error_code="GLOBAL_TERMINAL_REQUEST", message=message)


def alert_hit(kind: str, value: float, base: float, price: float, funding: float | None) -> bool:
    if kind == "above":
        return price >= value
    if kind == "below":
        return price <= value
    if kind == "up":
        return price >= base * (1 + value / 100)
    if kind == "down":
        return price <= base * (1 - value / 100)
    return funding is not None and abs(funding) * 100 >= value  # "funding": percent per hour


class GlobalTerminalService:
    def __init__(self, *, panels: Panels, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.panels = panels
        self.sessions = session_factory

    async def aclose(self) -> None:
        await self.panels.client.aclose()

    async def show(self, command: str, options: dict[str, str], *, user_id: UUID, is_owner: bool) -> dict[str, Any]:
        try:
            code, symbol = parse_command(command)
        except SourceError as exc:
            raise _bad(str(exc)) from None
        watch = (await self.layout(user_id))["watch"] if code == "MON" else []
        ask = Ask(user_id=user_id, is_owner=is_owner, symbol=symbol, options=options, watch=watch, now=datetime.now(timezone.utc))
        return await self.panels.run(code, ask)

    # --- Layout ---

    async def layout(self, user_id: UUID) -> dict[str, list[str]]:
        async with self.sessions() as session:
            row = await session.get(GlobalTerminalLayout, user_id)
        return {"commands": row.commands, "watch": row.watch} if row else {"commands": DEFAULT_COMMANDS, "watch": DEFAULT_WATCH}

    async def save_layout(self, user_id: UUID, *, commands: list[str] | None, watch: list[str] | None) -> dict[str, list[str]]:
        new = await self.layout(user_id)
        try:
            if commands is not None:
                new["commands"] = list(dict.fromkeys(" ".join(x for x in reversed(parse_command(c)) if x) for c in commands))
            if watch is not None:
                new["watch"] = list(dict.fromkeys(clean_symbol(s) for s in watch))
        except SourceError as exc:
            raise _bad(str(exc)) from None
        async with self.sessions() as session:
            await session.merge(GlobalTerminalLayout(owner_user_id=user_id, updated_at=datetime.now(timezone.utc), **new))
            await session.commit()
        return new

    # --- Price alerts ---

    async def alerts(self, user_id: UUID) -> list[GlobalPriceAlert]:
        async with self.sessions() as session:
            rows = await session.scalars(
                select(GlobalPriceAlert).where(GlobalPriceAlert.owner_user_id == user_id).order_by(GlobalPriceAlert.created_at.desc()).limit(MAX_ALERTS)
            )
            return list(rows)

    async def add_alert(self, user_id: UUID, *, symbol: str, kind: str, value: float) -> GlobalPriceAlert:
        try:
            row = await self.panels.markets.resolve(symbol, is_owner=True, user_id=user_id)
        except SourceError as exc:
            raise _bad(str(exc)) from None
        if kind == "funding" and row.get("funding") is None:
            raise _bad(f"{row['sym']} has no funding rate.")
        if alert_hit(kind, value, row["last"], row["last"], row.get("funding")):
            raise _bad(f"{row['sym']} is already there: it is at {row['last']:,.6g} now.")
        alert = GlobalPriceAlert(owner_user_id=user_id, symbol=row["sym"], kind=kind, value=value, base=row["last"], state="ARMED", created_at=datetime.now(timezone.utc))
        async with self.sessions() as session:
            count = await session.scalar(select(func.count()).select_from(GlobalPriceAlert).where(GlobalPriceAlert.owner_user_id == user_id))
            if (count or 0) >= MAX_ALERTS:
                raise _bad(f"You can keep {MAX_ALERTS} price alerts. Delete one first.", 409)
            session.add(alert)
            await session.commit()
            await session.refresh(alert)
        return alert

    async def delete_alert(self, user_id: UUID, alert_id: UUID) -> None:
        async with self.sessions() as session:
            done = await session.execute(delete(GlobalPriceAlert).where(GlobalPriceAlert.id == alert_id, GlobalPriceAlert.owner_user_id == user_id))
            await session.commit()
        if not done.rowcount:
            raise _bad("This alert no longer exists.", 404)

    async def mark_seen(self, user_id: UUID) -> None:
        async with self.sessions() as session:
            await session.execute(
                update(GlobalPriceAlert)
                .where(GlobalPriceAlert.owner_user_id == user_id, GlobalPriceAlert.state == "FIRED", GlobalPriceAlert.seen_at.is_(None))
                .values(seen_at=datetime.now(timezone.utc))
            )
            await session.commit()

    async def check_alerts(self) -> dict[str, int]:
        """Compare waiting alerts with the newest prices. A price kept from before a failure never fires one."""
        async with self.sessions() as session:
            waiting = list(await session.scalars(select(GlobalPriceAlert).where(GlobalPriceAlert.state == "ARMED").limit(1000)))
        prices: dict[tuple[UUID, str], Row | None] = {}
        fired = 0
        for alert in waiting:
            key = (alert.owner_user_id, alert.symbol)
            if key not in prices:
                try:
                    prices[key] = await self.panels.markets.resolve(alert.symbol, is_owner=True, user_id=alert.owner_user_id)
                except (SourceError, IFIException, TimeoutError) as exc:
                    logger.info("No price for the alert on %s: %s", alert.symbol, exc)
                    prices[key] = None
            row = prices[key]
            if row is None or row["old"] or not alert_hit(alert.kind, alert.value, alert.base, row["last"], row.get("funding")):
                continue
            async with self.sessions() as session:
                done = await session.execute(
                    update(GlobalPriceAlert)
                    .where(GlobalPriceAlert.id == alert.id, GlobalPriceAlert.state == "ARMED")
                    .values(state="FIRED", fired_at=datetime.now(timezone.utc), fired_price=row["last"])
                )
                await session.commit()
            fired += done.rowcount
        return {"waiting": len(waiting), "fired": fired}


def build_global_terminal(
    *, settings: Settings, session_factory: async_sessionmaker[AsyncSession], own_quotes: Any, sec_provider: Any,
    watched: Callable[[UUID], list[str]], transport: httpx.AsyncBaseTransport | None = None,
) -> GlobalTerminalService:
    accepted = [*settings.GLOBAL_SOURCES_ACCEPTED, *(p for p in settings.ACCEPTED_PROVIDER_TERMS if p == "BINANCE")]
    client = SourceClient(accepted=accepted, transport=transport)
    markets = Markets(client=client, own_quotes=own_quotes, watched=watched)
    companies = Companies(provider=sec_provider, enabled=settings.SEC_EDGAR_ENABLED, client=client)
    return GlobalTerminalService(panels=Panels(client=client, markets=markets, companies=companies), session_factory=session_factory)
