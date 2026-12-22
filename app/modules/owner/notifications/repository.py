from uuid import UUID

from sqlalchemy import select

from app.modules.owner.notifications.models import DueNotification
from app.shared.repository import BaseRepository

# (item_type, item_id, status, due_key)
NotificationKey = tuple[str, UUID, str, str]


class DueNotificationRepository(BaseRepository[DueNotification]):
    model = DueNotification

    async def sent_keys(self, user_id: UUID) -> set[NotificationKey]:

        result = await self.db.execute(
            select(
                DueNotification.item_type,
                DueNotification.item_id,
                DueNotification.status,
                DueNotification.due_key,
            ).where(DueNotification.user_id == user_id)
        )

        return {tuple(row) for row in result.all()}

    async def record(self, user_id: UUID, keys: list[NotificationKey]) -> None:

        self.db.add_all(
            DueNotification(
                user_id=user_id,
                item_type=item_type,
                item_id=item_id,
                status=status,
                due_key=due_key,
            )
            for item_type, item_id, status, due_key in keys
        )

        await self.db.commit()
