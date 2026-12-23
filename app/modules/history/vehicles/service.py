from uuid import UUID

from app.db.base import utc_now
from app.modules.catalog.vehicle_models.repository import VehicleModelRepository
from app.modules.history.mileage_logs.models import MileageLog
from app.modules.history.mileage_logs.service import MileageLogService
from app.modules.history.ownerships.models import VehicleOwnership
from app.modules.history.ownerships.service import OwnershipService, VehicleAccess
from app.modules.history.vehicles.models import Vehicle
from app.modules.history.vehicles.repository import VehicleRepository
from app.modules.history.vehicles.schemas import VehicleCreate, VehicleUpdate
from app.shared.exceptions import (
    ConflictException,
    NotFoundException,
    ValidationException,
)
from app.shared.pagination import PageParams

# Optional in `VehicleUpdate` (leave out to keep), but never clearable.
NON_NULLABLE_FIELDS = ("model_id", "year", "vin")


class VehicleService:

    def __init__(
        self,
        repository: VehicleRepository,
        model_repository: VehicleModelRepository,
        ownership_service: OwnershipService,
        mileage_log_service: MileageLogService,
    ):
        self.repository = repository
        self.model_repository = model_repository
        self.ownership_service = ownership_service
        self.mileage_log_service = mileage_log_service

    async def create(
        self,
        data: VehicleCreate,
        owner_id: UUID,
    ) -> tuple[Vehicle, VehicleAccess]:

        await self._ensure_model_exists(data.model_id)

        # A car whose owner deleted their account has nobody to transfer it
        # from: whoever registers its VIN next takes it over, history and
        # all. The vehicle's details stay as recorded.
        existing = await self.repository.get_by_vin(data.vin)

        if existing and not await self.ownership_service.has_current_owner(existing.id):
            await self.ownership_service.take_over(existing.id, owner_id)
            return existing, VehicleAccess.from_ended_at(None)

        await self._ensure_vin_is_free(data.vin)

        # Saved together with its first ownership period (and first
        # odometer reading, if given), in one commit.
        vehicle = Vehicle(
            **data.model_dump(),
            ownerships=[VehicleOwnership(user_id=owner_id)],
            mileage_logs=(
                [
                    MileageLog(
                        created_by_id=owner_id,
                        recorded_on=utc_now().date(),
                        odometer=data.current_mileage,
                    )
                ]
                if data.current_mileage is not None
                else []
            ),
        )

        vehicle = await self.repository.create(vehicle)

        return vehicle, VehicleAccess.from_ended_at(None)

    async def get(
        self,
        vehicle_id: UUID,
        user_id: UUID,
    ) -> tuple[Vehicle, VehicleAccess]:

        access = await self.ownership_service.require_access(
            vehicle_id,
            user_id,
        )

        return await self._get_vehicle(vehicle_id), access

    async def paginate(
        self,
        params: PageParams,
        user_id: UUID,
        include_past: bool = False,
    ) -> tuple[list[tuple[Vehicle, VehicleAccess]], int]:

        rows, total = await self.repository.paginate_for_user(
            user_id,
            params,
            include_past=include_past,
        )

        items = [
            (vehicle, VehicleAccess.from_ended_at(ended_at))
            for vehicle, ended_at in rows
        ]

        return items, total

    async def update(
        self,
        vehicle_id: UUID,
        data: VehicleUpdate,
        user_id: UUID,
    ) -> tuple[Vehicle, VehicleAccess]:

        access = await self.ownership_service.require_access(
            vehicle_id,
            user_id,
            write=True,
        )

        vehicle = await self._get_vehicle(vehicle_id)

        updates = data.model_dump(exclude_unset=True)

        for field in NON_NULLABLE_FIELDS:
            if field in updates and updates[field] is None:
                raise ValidationException(f"{field} cannot be empty")

        if "model_id" in updates:
            await self._ensure_model_exists(updates["model_id"])

        if "vin" in updates:
            await self._ensure_vin_is_free(
                updates["vin"],
                exclude_id=vehicle.id,
            )

        # Mileage isn't a plain field: a new value is logged as today's
        # reading, which then sets `current_mileage`.
        mileage = updates.pop("current_mileage", None)

        if mileage is not None and mileage != vehicle.current_mileage:
            await self.mileage_log_service.add_reading(
                vehicle_id,
                utc_now().date(),
                mileage,
                user_id,
            )

        for field, value in updates.items():
            setattr(vehicle, field, value)

        return await self.repository.save(vehicle), access

    async def delete(self, vehicle_id: UUID, user_id: UUID) -> None:

        await self.ownership_service.require_access(
            vehicle_id,
            user_id,
            write=True,
        )

        # Once a car has been sold, its history belongs to everyone who has
        # owned it — the current owner can't wipe it.
        if await self.ownership_service.has_changed_hands(vehicle_id):
            raise ConflictException(
                "This vehicle has had previous owners, so its history "
                "can't be deleted"
            )

        vehicle = await self._get_vehicle(vehicle_id)

        await self.repository.delete(vehicle)

    async def delete_for_account(self, vehicle_ids: list[UUID]) -> None:
        """Delete vehicles as part of deleting their only-ever owner's
        account. Their records, documents and files go with them."""

        for vehicle_id in vehicle_ids:
            vehicle = await self.repository.get_by_id(vehicle_id)

            if vehicle:
                await self.repository.delete(vehicle)

    async def _get_vehicle(self, vehicle_id: UUID) -> Vehicle:
        """Load a vehicle whose access has already been checked."""

        vehicle = await self.repository.get_by_id(vehicle_id)

        if not vehicle:
            raise NotFoundException("Vehicle not found")

        return vehicle

    async def _ensure_model_exists(self, model_id: UUID) -> None:

        if not await self.model_repository.get_by_id(model_id):
            raise NotFoundException("Vehicle model not found")

    async def _ensure_vin_is_free(
        self,
        vin: str,
        exclude_id: UUID | None = None,
    ) -> None:
        """The unique index is the real guarantee — this just makes the
        common case a clear 409 instead of an integrity error."""

        existing = await self.repository.get_by_vin(vin)

        if existing and existing.id != exclude_id:
            raise ConflictException(
                "A vehicle with this VIN is already registered. If you've "
                "bought it, ask the current owner to transfer it to you."
            )
