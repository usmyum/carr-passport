from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.catalog.vehicle_models.repository import VehicleModelRepository
from app.modules.history.mileage_logs.dependencies import get_mileage_log_service
from app.modules.history.mileage_logs.service import MileageLogService
from app.modules.history.ownerships.dependencies import get_ownership_service
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.vehicles.repository import VehicleRepository
from app.modules.history.vehicles.service import VehicleService


def get_vehicle_service(
    db: AsyncSession = Depends(get_db),
    ownership_service: OwnershipService = Depends(get_ownership_service),
    mileage_log_service: MileageLogService = Depends(get_mileage_log_service),
) -> VehicleService:

    return VehicleService(
        repository=VehicleRepository(db),
        model_repository=VehicleModelRepository(db),
        ownership_service=ownership_service,
        mileage_log_service=mileage_log_service,
    )
