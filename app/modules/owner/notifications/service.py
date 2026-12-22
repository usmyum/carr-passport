import logging

from app.modules.accounts.users.models import User
from app.modules.accounts.users.repository import UserRepository
from app.modules.owner.dashboard.schemas import DueItem
from app.modules.owner.dashboard.service import DashboardService
from app.modules.owner.notifications.emails import due_email
from app.modules.owner.notifications.repository import (
    DueNotificationRepository,
    NotificationKey,
)
from app.shared.email import EmailSender

logger = logging.getLogger(__name__)

# Emails go out around this hour in each user's own time zone.
SEND_AT_LOCAL_HOUR = 8


def notification_key(item: DueItem) -> NotificationKey:
    return (
        item.type,
        item.id,
        item.status,
        f"{item.due_on or ''}|{item.due_mileage or ''}",
    )


class DueNotificationService:
    """Emails owners about reminders and documents coming due.

    What counts as due is the dashboard's call, so an email never says
    something different from the app.
    """

    def __init__(
        self,
        repository: DueNotificationRepository,
        user_repository: UserRepository,
        dashboard_service: DashboardService,
        email_sender: EmailSender,
    ):
        self.repository = repository
        self.user_repository = user_repository
        self.dashboard_service = dashboard_service
        self.email_sender = email_sender

    async def send_due_emails(self) -> int:
        """Email everyone for whom it's now `SEND_AT_LOCAL_HOUR` about
        what's newly due. Returns how many emails were sent.

        Runs hourly. If a run is missed, the next morning's sends it: what
        has been sent is recorded per item, not per day.
        """

        users = await self.user_repository.list_for_reminder_emails(
            SEND_AT_LOCAL_HOUR
        )

        sent = 0

        for user in users:
            if await self._email_user(user):
                sent += 1

        return sent

    async def _email_user(self, user: User) -> bool:

        due = (await self.dashboard_service.get(user.id)).due
        already_sent = await self.repository.sent_keys(user.id)

        new = [item for item in due if notification_key(item) not in already_sent]

        if not new:
            return False

        try:
            await self.email_sender.send(due_email(user, new))
        except Exception:
            # Nothing recorded, so tomorrow's run tries again. One bad
            # address mustn't stop everyone else's email.
            logger.exception("Could not send the due email to user %s", user.id)
            return False

        await self.repository.record(
            user.id,
            [notification_key(item) for item in new],
        )

        return True
