"""Background check of waiting paper orders and position values against the latest prices."""

import logging

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.paper_trading.models import PaperAccountModel, PaperOrderModel, PaperPositionModel
from app.paper_trading.service import OPEN_STATUSES, PaperTradingService
from app.security.models import SecurityUserModel

logger = logging.getLogger(__name__)


async def refresh_paper_accounts(
    factory: async_sessionmaker[AsyncSession], service: PaperTradingService
) -> dict[str, int]:
    """Fill waiting orders whose price has been reached, then revalue open positions."""
    done = {"orders": 0, "positions": 0}
    if service.settings.ENABLE_LIVE_TRADING or not service.settings.ENABLE_PAPER_TRADING:
        return done

    # Accounts without a user, or whose user is disabled, stay as they are.
    # Without login the owner is not in the user table, so a missing user is allowed.
    in_use = (
        select(PaperAccountModel.account_id)
        .outerjoin(SecurityUserModel, SecurityUserModel.user_id == PaperAccountModel.owner_user_id)
        .where(
            PaperAccountModel.is_active,
            PaperAccountModel.owner_user_id.is_not(None),
            or_(SecurityUserModel.user_id.is_(None), SecurityUserModel.status == "ACTIVE"),
        )
    )
    async with factory() as session:
        order_ids = (
            await session.scalars(
                select(PaperOrderModel.order_id)
                .where(PaperOrderModel.status.in_(OPEN_STATUSES), PaperOrderModel.account_id.in_(in_use))
                .order_by(PaperOrderModel.created_at)
            )
        ).all()

    # One transaction each, so a problem with one order or account does not stop the others.
    for order_id in order_ids:
        try:
            async with factory() as session:
                if await service.check_open_order(order_id=order_id, session=session):
                    await session.commit()
                    done["orders"] += 1
        except Exception as exc:
            logger.warning("Waiting paper order %s was not checked: %s", order_id, exc)

    async with factory() as session:
        account_ids = (
            await session.scalars(
                select(PaperPositionModel.account_id)
                .where(PaperPositionModel.quantity != 0, PaperPositionModel.account_id.in_(in_use))
                .distinct()
            )
        ).all()
    for account_id in account_ids:
        try:
            async with factory() as session:
                changed = await service.update_position_values(account_id=account_id, session=session)
                if changed:
                    await session.commit()
                    done["positions"] += changed
        except Exception as exc:
            logger.warning("Positions of paper account %s were not revalued: %s", account_id, exc)
    return done
