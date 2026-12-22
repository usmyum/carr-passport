"""Background jobs for this domain. Thin, like `router.py`: build the
service, call it. Scheduled in `app/worker.py`."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.users.repository import (
    OneTimeTokenRepository,
    RefreshTokenRepository,
    UserRepository,
)
from app.modules.accounts.users.service import UserService
from app.shared.email import get_email_sender

logger = logging.getLogger(__name__)


def build_user_service(db: AsyncSession) -> UserService:

    return UserService(
        repository=UserRepository(db),
        refresh_token_repository=RefreshTokenRepository(db),
        one_time_token_repository=OneTimeTokenRepository(db),
        email_sender=get_email_sender(),
    )


async def purge_expired_tokens(db: AsyncSession) -> None:

    deleted = await build_user_service(db).purge_expired_tokens()

    logger.info("Purged %d expired tokens", deleted)
