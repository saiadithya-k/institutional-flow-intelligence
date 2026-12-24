"""Ownership disclosure analytics (13F rankings, QoQ position changes, 13D/G, Form 4)."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.market_data.providers.sec_edgar.constants import FORM4_TRANSACTION_CODES
from app.market_data.providers.sec_edgar.validators import normalize_cik
from app.sec_edgar.models import (
    Sec13FHolding,
    SecInsiderTransaction,
    SecOwnershipDisclosure,
)


class Manager13FRankItem(BaseModel):
    manager_cik: str
    manager_name: str
    report_period: date
    total_reported_value: Decimal
    value_units: str
    positions_count: int
    evidence_class: str = "PERIODIC_13F_DISCLOSED_HOLDINGS"


class Position13FChangeItem(BaseModel):
    manager_cik: str
    cusip: str
    issuer_name: str
    previous_period: date
    current_period: date
    previous_shares: Decimal
    current_shares: Decimal
    share_change: Decimal
    change_classification: str
    evidence_class: str = "INFERRED_POSITION_CHANGE_FROM_13F"
    qualification_note: str = (
        "Inferred from periodic 13F snapshots; not a verified trade execution. "
        "Subject to amendments, CUSIP changes, and corporate actions."
    )


class SecOwnershipAnalyticsService:
    """Computes disclosed institutional holdings & insider activity summaries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def rank_13f_managers(
        self, *, report_period: date | None = None, limit: int = 50
    ) -> list[Manager13FRankItem]:
        stmt = select(
            Sec13FHolding.manager_cik,
            Sec13FHolding.manager_name,
            Sec13FHolding.report_period,
            Sec13FHolding.value_units,
            func.sum(Sec13FHolding.value_reported).label("total_value"),
            func.count(Sec13FHolding.id).label("positions"),
        )
        if report_period:
            stmt = stmt.where(Sec13FHolding.report_period == report_period)
        stmt = (
            stmt.group_by(
                Sec13FHolding.manager_cik,
                Sec13FHolding.manager_name,
                Sec13FHolding.report_period,
                Sec13FHolding.value_units,
            )
            .order_by(desc("total_value"))
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            Manager13FRankItem(
                manager_cik=r.manager_cik,
                manager_name=r.manager_name,
                report_period=r.report_period,
                total_reported_value=r.total_value,
                value_units=r.value_units,
                positions_count=int(r.positions),
            )
            for r in rows
        ]

    async def compare_13f_positions(
        self,
        *,
        manager_cik: str,
        current_period: date,
        previous_period: date,
    ) -> list[Position13FChangeItem]:
        cik = normalize_cik(manager_cik)
        curr_rows = list(
            (
                await self.session.execute(
                    select(Sec13FHolding).where(
                        Sec13FHolding.manager_cik == cik,
                        Sec13FHolding.report_period == current_period,
                    )
                )
            )
            .scalars()
            .all()
        )
        prev_rows = list(
            (
                await self.session.execute(
                    select(Sec13FHolding).where(
                        Sec13FHolding.manager_cik == cik,
                        Sec13FHolding.report_period == previous_period,
                    )
                )
            )
            .scalars()
            .all()
        )

        curr_by_cusip: dict[str, tuple[Decimal, str]] = {}
        for r in curr_rows:
            prev_s, _ = curr_by_cusip.get(r.cusip, (Decimal("0"), r.issuer_name))
            curr_by_cusip[r.cusip] = (prev_s + r.shares_or_principal, r.issuer_name)

        prev_by_cusip: dict[str, tuple[Decimal, str]] = {}
        for r in prev_rows:
            prev_s, _ = prev_by_cusip.get(r.cusip, (Decimal("0"), r.issuer_name))
            prev_by_cusip[r.cusip] = (prev_s + r.shares_or_principal, r.issuer_name)

        all_cusips = sorted(set(curr_by_cusip.keys()) | set(prev_by_cusip.keys()))
        changes: list[Position13FChangeItem] = []
        for cusip in all_cusips:
            c_sh, c_name = curr_by_cusip.get(cusip, (Decimal("0"), ""))
            p_sh, p_name = prev_by_cusip.get(cusip, (Decimal("0"), ""))
            diff = c_sh - p_sh
            if p_sh == 0 and c_sh > 0:
                cls = "NEW_POSITION"
            elif c_sh == 0 and p_sh > 0:
                cls = "EXITED_POSITION"
            elif diff > 0:
                cls = "INCREASED"
            elif diff < 0:
                cls = "DECREASED"
            else:
                cls = "UNCHANGED"

            changes.append(
                Position13FChangeItem(
                    manager_cik=cik,
                    cusip=cusip,
                    issuer_name=c_name or p_name,
                    previous_period=previous_period,
                    current_period=current_period,
                    previous_shares=p_sh,
                    current_shares=c_sh,
                    share_change=diff,
                    change_classification=cls,
                )
            )
        return changes

    @staticmethod
    def describe_form4_code(code: str) -> str:
        return FORM4_TRANSACTION_CODES.get(code.upper(), "Other SEC transaction code")

