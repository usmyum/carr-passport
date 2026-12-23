from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.modules.accounts.ai_usage.models import AiUsage
from app.modules.accounts.billing.models import Subscription
from app.modules.catalog.vehicle_models.models import VehicleModel
from app.modules.history.mileage_logs.models import MileageLog
from app.modules.history.ownerships.models import VehicleOwnership
from app.modules.history.receipts.models import Receipt
from app.modules.history.service_records.models import ServiceRecord
from app.modules.history.vehicles.models import Vehicle
from app.modules.owner.documents.models import VehicleDocument
from app.modules.owner.receipt_scans.models import ReceiptScan
from app.modules.owner.reminders.models import Reminder
from app.modules.owner.shares.models import VehicleShare


class PrivacyRepository:
    """Read-only queries for a user's data export, across every module's
    tables. Like the dashboard's, it owns no table of its own."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _rows(self, model, *filters) -> list[Any]:
        result = await self.db.scalars(select(model).where(*filters))
        return list(result.all())

    async def ownerships(self, user_id: UUID) -> list[VehicleOwnership]:
        return await self._rows(VehicleOwnership, VehicleOwnership.user_id == user_id)

    async def vehicles(self, vehicle_ids: set[UUID]) -> list[Vehicle]:
        result = await self.db.scalars(
            select(Vehicle)
            .where(Vehicle.id.in_(vehicle_ids))
            .options(joinedload(Vehicle.model).joinedload(VehicleModel.make))
        )
        return list(result.all())

    async def service_records(self, user_id: UUID) -> list[ServiceRecord]:
        return await self._rows(ServiceRecord, ServiceRecord.created_by_id == user_id)

    async def receipts(self, record_ids: list[UUID]) -> list[Receipt]:
        return await self._rows(Receipt, Receipt.service_record_id.in_(record_ids))

    async def mileage_logs(self, user_id: UUID) -> list[MileageLog]:
        return await self._rows(MileageLog, MileageLog.created_by_id == user_id)

    async def documents(self, user_id: UUID) -> list[VehicleDocument]:
        return await self._rows(VehicleDocument, VehicleDocument.created_by_id == user_id)

    async def reminders(self, user_id: UUID) -> list[Reminder]:
        return await self._rows(Reminder, Reminder.created_by_id == user_id)

    async def shares(self, user_id: UUID) -> list[VehicleShare]:
        return await self._rows(VehicleShare, VehicleShare.created_by_id == user_id)

    async def receipt_scans(self, user_id: UUID) -> list[ReceiptScan]:
        return await self._rows(ReceiptScan, ReceiptScan.user_id == user_id)

    async def ai_usage(self, user_id: UUID) -> list[AiUsage]:
        return await self._rows(AiUsage, AiUsage.user_id == user_id)

    async def subscription(self, user_id: UUID) -> Subscription | None:
        rows = await self._rows(Subscription, Subscription.user_id == user_id)
        return rows[0] if rows else None
