"""Background jobs for this domain. Scheduled in `app/worker.py`."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.users.repository import UserRepository
from app.modules.owner.dashboard.repository import DashboardRepository
from app.modules.owner.dashboard.service import DashboardService
from app.modules.owner.notifications.repository import DueNotificationRepository
from app.modules.owner.notifications.service import DueNotificationService
from app.shared.email import EmailSender, get_email_sender

logger = logging.getLogger(__name__)


def build_due_notification_service(
    db: AsyncSession,
    email_sender: EmailSender,
) -> DueNotificationService:

    return DueNotificationService(
        repository=DueNotificationRepository(db),
        user_repository=UserRepository(db),
        dashboard_service=DashboardService(DashboardRepository(db)),
        email_sender=email_sender,
    )


async def send_due_emails(db: AsyncSession) -> None:

    service = build_due_notification_service(db, get_email_sender())

    sent = await service.send_due_emails()

    logger.info("Sent %d due-item emails", sent)
