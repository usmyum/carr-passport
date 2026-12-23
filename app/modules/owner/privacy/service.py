"""A user's right to their data: a copy of it, and deleting it.

What deletion keeps, and why (decided 2026-12-23):
- Service records they added to cars they've sold stay with those cars,
  without them (`created_by_id` becomes NULL). The car's history is what
  the next owners and buyers rely on, and it no longer identifies anyone.
- Cars only they ever owned are deleted, history and files included.
- Cars that had earlier owners keep their history and become ownerless;
  the next person to register the VIN takes them over.
- Ownership periods stay, without the person, so owner counts stay true.
- Everything private goes: the account, documents, reminders, scans,
  share links, AI usage, tokens (database cascades), and stored files
  (the file-cleanup queue).
"""

import logging
from datetime import UTC, datetime
from typing import Any

from app.modules.accounts.billing.models import Subscription
from app.modules.accounts.users.models import User
from app.modules.accounts.users.repository import UserRepository
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.vehicles.service import VehicleService
from app.modules.owner.privacy.emails import account_deleted_email
from app.modules.owner.privacy.repository import PrivacyRepository
from app.shared.email import EmailSender
from app.shared.exceptions import ConflictException, ForbiddenException
from app.shared.security import verify_password
from app.shared.storage import Storage

logger = logging.getLogger(__name__)

# Internal or secret columns that never go in an export.
NEVER_EXPORTED = {"password_hash", "file_key", "extraction"}

# Download links in an export work this long.
EXPORT_LINK_SECONDS = 7 * 24 * 3600

# Stripe statuses that mean the subscription will charge again.
RENEWING = {"active", "trialing", "past_due", "unpaid", "incomplete"}


def columns(row: Any) -> dict:
    return {
        column.name: getattr(row, column.name)
        for column in row.__table__.columns
        if column.name not in NEVER_EXPORTED
    }


class PrivacyService:

    def __init__(
        self,
        repository: PrivacyRepository,
        user_repository: UserRepository,
        ownership_service: OwnershipService,
        vehicle_service: VehicleService,
        storage: Storage,
        email_sender: EmailSender,
    ):
        self.repository = repository
        self.user_repository = user_repository
        self.ownership_service = ownership_service
        self.vehicle_service = vehicle_service
        self.storage = storage
        self.email_sender = email_sender

    # ---- export --------------------------------------------------------------

    async def export(self, user: User) -> dict:
        """Everything stored about `user`, as one JSON document. Files come
        as download links that work for a week."""

        ownerships = await self.repository.ownerships(user.id)
        vehicles = await self.repository.vehicles({o.vehicle_id for o in ownerships})
        records = await self.repository.service_records(user.id)
        receipts = await self.repository.receipts([r.id for r in records])
        documents = await self.repository.documents(user.id)
        subscription = await self.repository.subscription(user.id)

        return {
            "exported_at": datetime.now(UTC),
            "account": columns(user),
            "subscription": columns(subscription) if subscription else None,
            "vehicles": [
                {
                    **columns(vehicle),
                    "make": vehicle.model.make.name,
                    "model": vehicle.model.name,
                }
                for vehicle in vehicles
            ],
            "ownership_periods": [columns(o) for o in ownerships],
            "service_records": [columns(r) for r in records],
            "receipts": [await self._with_link(r) for r in receipts],
            "mileage_readings": [
                columns(m) for m in await self.repository.mileage_logs(user.id)
            ],
            "documents": [await self._with_link(d) for d in documents],
            "reminders": [columns(r) for r in await self.repository.reminders(user.id)],
            "share_links": [columns(s) for s in await self.repository.shares(user.id)],
            "receipt_scans": [
                columns(s) for s in await self.repository.receipt_scans(user.id)
            ],
            "ai_usage": [columns(a) for a in await self.repository.ai_usage(user.id)],
        }

    async def _with_link(self, row: Any) -> dict:
        return {
            **columns(row),
            "download_url": await self.storage.get_url(
                row.file_key,
                expires_in=EXPORT_LINK_SECONDS,
            ),
        }

    # ---- deletion ------------------------------------------------------------

    async def delete_account(self, user: User, password: str) -> None:
        """Delete `user` and their data (see the module docstring).

        Each step commits on its own and the account goes last, so if a
        step fails the user can simply try again.
        """

        if not await verify_password(password, user.password_hash):
            raise ForbiddenException("That password isn't right")

        self._ensure_not_billed(await self.repository.subscription(user.id))

        email = user.email

        sole_vehicles = await self.ownership_service.give_up_for_account_deletion(
            user.id
        )
        await self.vehicle_service.delete_for_account(sole_vehicles)

        await self.user_repository.delete(user)

        logger.info(
            "Deleted an account (%d vehicles deleted with it)",
            len(sole_vehicles),
        )

        try:
            await self.email_sender.send(account_deleted_email(email))
        except Exception:
            # The account is gone either way; the email is a courtesy.
            logger.exception("Could not send the account-deleted email")

    @staticmethod
    def _ensure_not_billed(subscription: Subscription | None) -> None:
        """Deleting the account must not leave Stripe charging the card."""

        if (
            subscription
            and subscription.status in RENEWING
            and not subscription.cancel_at_period_end
        ):
            raise ConflictException(
                "Your Pro plan is still renewing. Cancel it in billing "
                "(POST /billing/portal) first, then delete your account."
            )
