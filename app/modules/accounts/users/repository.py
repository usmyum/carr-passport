from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, extract, func, select, update

from app.modules.accounts.users.models import OneTimeToken, RefreshToken, User
from app.shared.repository import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        return await self.find_one(User.email == email)

    async def list_for_reminder_emails(self, local_hour: int) -> list[User]:
        """Verified users who want reminder emails and for whom it's now
        `local_hour` o'clock, in their own time zone."""

        local_now = func.timezone(User.timezone, func.now())

        result = await self.db.scalars(
            select(User)
            .where(
                User.email_reminders.is_(True),
                User.email_verified_at.is_not(None),
                extract("hour", local_now) == local_hour,
            )
            .order_by(User.id)
        )

        return list(result.all())


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    model = RefreshToken

    async def revoke_family(self, family_id: str, now: datetime) -> None:
        await self._revoke(RefreshToken.family_id == family_id, now)

    async def revoke_all_for_user(self, user_id: UUID, now: datetime) -> None:
        await self._revoke(RefreshToken.user_id == user_id, now)

    async def delete_expired(self, now: datetime) -> int:
        """An expired refresh token is rejected before it's looked up, so
        its row no longer protects anything."""

        return await _delete_expired(self.db, RefreshToken, now)

    async def _revoke(self, condition, now: datetime) -> None:

        await self.db.execute(
            update(RefreshToken)
            .where(condition, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )

        await self.db.commit()


class OneTimeTokenRepository(BaseRepository[OneTimeToken]):
    model = OneTimeToken

    async def get_by_hash(self, token_hash: str) -> OneTimeToken | None:
        return await self.find_one(OneTimeToken.token_hash == token_hash)

    async def invalidate_unused(
        self,
        user_id: UUID,
        purpose: str,
        now: datetime,
    ) -> None:
        """Retire older links of this kind — only the newest email works."""

        await self.db.execute(
            update(OneTimeToken)
            .where(
                OneTimeToken.user_id == user_id,
                OneTimeToken.purpose == purpose,
                OneTimeToken.used_at.is_(None),
            )
            .values(used_at=now)
        )

    async def delete_expired(self, now: datetime) -> int:
        return await _delete_expired(self.db, OneTimeToken, now)


async def _delete_expired(db, model, now: datetime) -> int:

    result = await db.execute(
        delete(model).where(model.expires_at < now)
    )

    await db.commit()

    return result.rowcount
