"""Adds the starter list to the database. It never changes or removes rows that already exist."""

import csv
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.market_data.aggregation.models import MarketSectorClassification
from app.market_data.exchanges.registry import ExchangeRegistry
from app.market_data.instruments.models import Exchange, Instrument
from app.market_data.instruments.repository import InstrumentRepository

STARTER_LIST = Path(__file__).with_name("starter_list.csv")
SOURCE = "IFI_STARTER_LIST"
# The list holds each company's present sector, so it is not applied to dates before this.
EFFECTIVE_FROM = datetime(2024, 1, 1, tzinfo=timezone.utc)


def read_starter_list(path: Path = STARTER_LIST) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


async def load_starter_list(session: AsyncSession) -> dict[str, int]:
    """Insert the missing exchanges, instruments and sectors, then commit. Returns what was added."""
    rows = read_starter_list()
    registry = ExchangeRegistry()
    repo = InstrumentRepository(session)
    known = set((await session.scalars(select(Exchange.exchange_code))).all())
    venues = {}
    for code in dict.fromkeys(r["exchange"] for r in rows):
        venues[code] = await repo.get_or_create_exchange(registry.require(code))

    values = []
    for r in rows:
        venue = venues[r["exchange"]]
        crypto = venue.market == "CRYPTO"
        values.append(
            {
                "exchange_id": venue.id,
                "market": venue.market,
                "asset_class": r["asset_class"],
                "symbol": r["symbol"],
                "trading_symbol": r["symbol"],
                "name": r["name"],
                "currency": venue.currency,
                "base_asset": r["symbol"].removesuffix(venue.currency) if crypto else None,
                "quote_asset": venue.currency if crypto else None,
                "status": "ACTIVE",
                "metadata_json": {"source": SOURCE},
            }
        )
    added = await session.execute(
        pg_insert(Instrument)
        .values(values)
        .on_conflict_do_nothing(constraint="uq_instruments_exchange_symbol_asset_class")
        .returning(Instrument.id)
    )
    added_instruments = len(added.all())

    ids = {
        (exchange_id, symbol, asset_class): iid
        for iid, exchange_id, symbol, asset_class in await session.execute(
            select(Instrument.id, Instrument.exchange_id, Instrument.symbol, Instrument.asset_class)
        )
    }
    classified = {
        (key, market)
        for key, market in await session.execute(
            select(MarketSectorClassification.provider_instrument_key, MarketSectorClassification.market)
        )
    }
    added_sectors = 0
    for r in rows:
        venue = venues[r["exchange"]]
        if not r["sector"] or (r["symbol"], venue.market) in classified:
            continue
        session.add(
            MarketSectorClassification(
                provider_instrument_key=r["symbol"],
                instrument_id=ids[(venue.id, r["symbol"], r["asset_class"])],
                market=venue.market,
                sector_id=r["sector"].upper().replace(" ", "_"),
                sector_name=r["sector"],
                classification_source=SOURCE,
                effective_from=EFFECTIVE_FROM,
            )
        )
        added_sectors += 1
    await session.commit()
    return {
        "exchanges": len(set(venues) - known),
        "instruments": added_instruments,
        "sectors": added_sectors,
    }
