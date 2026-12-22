import asyncio
from datetime import timedelta
from uuid import UUID

from app.db.base import utc_now
from app.modules.accounts.ai_usage.models import AiFeature
from app.modules.accounts.ai_usage.service import AiAllowanceService
from app.modules.accounts.users.models import User
from app.modules.history.mileage_logs.repository import MileageLogRepository
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.vehicles.repository import VehicleRepository
from app.modules.owner.shares.checks import check_history
from app.modules.owner.shares.models import VehicleShare
from app.modules.owner.shares.pdf import render_history_pdf
from app.modules.owner.shares.repository import HistoryRepository, ShareRepository
from app.modules.owner.shares.schemas import (
    HistorySummary,
    PublicHistory,
    PublicMileageReading,
    PublicServiceRecord,
    PublicVehicle,
    ShareCreate,
)
from app.shared.ai import HistorySummarizer
from app.shared.exceptions import NotFoundException
from app.shared.i18n import totals_by_currency
from app.shared.security import generate_one_time_token


class ShareService:

    def __init__(
        self,
        repository: ShareRepository,
        history_repository: HistoryRepository,
        vehicle_repository: VehicleRepository,
        mileage_log_repository: MileageLogRepository,
        ownership_service: OwnershipService,
        allowance_service: AiAllowanceService,
    ):
        self.repository = repository
        self.history_repository = history_repository
        self.vehicle_repository = vehicle_repository
        self.mileage_log_repository = mileage_log_repository
        self.ownership_service = ownership_service
        self.allowance_service = allowance_service

    # ---- the owner's side ---------------------------------------------------

    async def create(
        self,
        vehicle_id: UUID,
        data: ShareCreate,
        user_id: UUID,
    ) -> VehicleShare:

        await self.ownership_service.require_access(
            vehicle_id,
            user_id,
            write=True,
        )

        share = VehicleShare(
            vehicle_id=vehicle_id,
            created_by_id=user_id,
            token=generate_one_time_token(),
            expires_at=utc_now() + timedelta(days=data.expires_in_days),
        )

        return await self.repository.create(share)

    async def list_for_vehicle(
        self,
        vehicle_id: UUID,
        user_id: UUID,
    ) -> list[VehicleShare]:

        await self.ownership_service.require_access(
            vehicle_id,
            user_id,
            write=True,
        )

        return await self.repository.list_for_vehicle(vehicle_id, user_id)

    async def revoke(self, share_id: UUID, user_id: UUID) -> None:

        share = await self._get_own_share(share_id, user_id)

        if share.revoked_at is None:
            share.revoked_at = utc_now()
            await self.repository.save(share)

    async def summarize(
        self,
        share_id: UUID,
        user: User,
        summarizer: HistorySummarizer,
    ) -> VehicleShare:
        """Have AI write a summary of the history for this link's buyer.

        The model sees exactly what the buyer sees (minus VIN and plate),
        never anything about the owner. Calling again rewrites it.
        """

        share = await self._get_own_share(share_id, user.id)

        await self.ownership_service.require_access(
            share.vehicle_id,
            user.id,
            write=True,
        )

        await self.allowance_service.ensure_available(user)

        history = await self._build_history(share)

        result = await summarizer.summarize(
            facts=self._facts_for_ai(history),
            language=user.locale or "en",
        )

        await self.allowance_service.record(
            user,
            AiFeature.HISTORY_SUMMARY,
            result.usage,
        )

        share.summary = result.output
        share.summary_generated_at = utc_now()

        return await self.repository.save(share)

    async def remove_summary(self, share_id: UUID, user_id: UUID) -> None:

        share = await self._get_own_share(share_id, user_id)

        share.summary = None
        share.summary_generated_at = None
        await self.repository.save(share)

    # ---- the public side (no login) -----------------------------------------

    async def get_public_history(self, token: str) -> PublicHistory:

        share = await self._get_active_share(token)

        share.view_count += 1
        share.last_viewed_at = utc_now()
        await self.repository.save(share)

        return await self._build_history(share)

    async def _build_history(self, share: VehicleShare) -> PublicHistory:

        vehicle = await self.vehicle_repository.get_with_model(share.vehicle_id)
        records = await self.history_repository.records_with_receipt_counts(
            share.vehicle_id
        )
        readings = await self.mileage_log_repository.list_for_vehicle(
            share.vehicle_id
        )

        make = vehicle.model.make.name
        model = vehicle.model.name

        service_records = [
            PublicServiceRecord(
                service_date=record.service_date,
                odometer_reading=record.odometer_reading,
                service_type=record.service_type,
                description=record.description,
                cost=record.cost,
                currency=record.currency,
                garage=record.garage.name if record.garage else None,
                receipt_count=receipt_count,
            )
            for record, receipt_count in records
        ]
        mileage = [
            PublicMileageReading(
                recorded_on=reading.recorded_on,
                odometer=reading.odometer,
            )
            for reading in readings
        ]

        return PublicHistory(
            vehicle=PublicVehicle(
                name=f"{vehicle.year} {make} {model}",
                year=vehicle.year,
                make=make,
                model=model,
                vin=vehicle.vin,
                registration_number=vehicle.registration_number,
                registration_country=vehicle.registration_country,
                current_mileage=vehicle.current_mileage,
                owner_count=await self.ownership_service.count_owners(vehicle.id),
            ),
            service_records=service_records,
            mileage=mileage,
            total_spend=totals_by_currency(
                (record.currency, record.cost)
                for record, _ in records
                if record.cost is not None
            ),
            checks=check_history(service_records, mileage, utc_now().date()),
            summary=(
                HistorySummary(
                    text=share.summary,
                    generated_at=share.summary_generated_at,
                )
                if share.summary
                else None
            ),
            generated_at=utc_now(),
            link_expires_at=share.expires_at,
        )

    async def get_public_pdf(self, token: str) -> tuple[bytes, str]:
        """The PDF bytes and a filename for the download."""

        history = await self.get_public_history(token)

        # Rendering is CPU work in a sync library — keep it off the loop.
        content = await asyncio.to_thread(render_history_pdf, history)

        return content, f"vehicle-history-{history.vehicle.vin}.pdf"

    async def _get_own_share(self, share_id: UUID, user_id: UUID) -> VehicleShare:

        share = await self.repository.get_by_id(share_id)

        if not share or share.created_by_id != user_id:
            raise NotFoundException("Share link not found")

        return share

    @staticmethod
    def _facts_for_ai(history: PublicHistory) -> dict:
        """What the model is told: the public history without identifiers
        (VIN, plate) it doesn't need, and without the old summary."""

        facts = history.model_dump(
            mode="json",
            exclude={
                "vehicle": {"vin", "registration_number"},
                "summary": True,
                "generated_at": True,
                "link_expires_at": True,
                "disclaimer": True,
            },
        )
        facts["today"] = utc_now().date().isoformat()

        return facts

    async def _get_active_share(self, token: str) -> VehicleShare:

        share = await self.repository.get_by_token(token)

        # One answer for every way a link can be dead, so the response
        # doesn't reveal whether a token ever existed.
        if (
            not share
            or share.revoked_at is not None
            or share.expires_at <= utc_now()
            or not await self.ownership_service.is_current_owner(
                share.vehicle_id,
                share.created_by_id,
            )
        ):
            raise NotFoundException("This link is invalid or has expired")

        return share
