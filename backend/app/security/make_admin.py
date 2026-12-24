"""Give an existing account full access: python -m app.security.make_admin <username>

Run it on the server. It is the way to get the first administrator after login is turned on.
"""

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.database.session import create_db_engine, create_session_factory
from app.security.enums import RoleName, SecurityAuditEventType, UserStatus
from app.security.models import SecurityUserModel, SecurityUserRoleModel
from app.security.service import SecurityService


async def make_admin(username: str, *, session: AsyncSession, service: SecurityService) -> None:
    """Make an active account a super admin and record it in the audit log."""
    user = await session.scalar(select(SecurityUserModel).where(SecurityUserModel.username == username))
    if user is None:
        raise ValueError(f"There is no account named '{username}'.")
    if user.status != UserStatus.ACTIVE.value:
        raise ValueError(f"The account '{username}' is not active.")
    await service.seed_rbac(session)
    user.is_super_admin = True
    await session.execute(
        pg_insert(SecurityUserRoleModel)
        .values(user_id=user.user_id, role_name=RoleName.SUPER_ADMIN.value)
        .on_conflict_do_nothing()
    )
    await service.record_audit(
        session=session,
        event_type=SecurityAuditEventType.ROLE_ASSIGNED,
        target_user_id=user.user_id,
        details={"role": RoleName.SUPER_ADMIN.value, "source": "make_admin command"},
    )
    await session.commit()


async def _main(username: str) -> None:
    settings = get_settings()
    engine = create_db_engine(settings.DATABASE_URL)
    try:
        async with create_session_factory(engine)() as session:
            await make_admin(username, session=session, service=SecurityService(settings=settings))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.security.make_admin <username>")
    try:
        asyncio.run(_main(sys.argv[1]))
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"'{sys.argv[1]}' is now an administrator. Sign out and in again.")
