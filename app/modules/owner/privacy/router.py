from fastapi import APIRouter, Depends, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.accounts.users.dependencies import CurrentUser
from app.modules.accounts.users.repository import UserRepository
from app.modules.history.ownerships.dependencies import get_ownership_service
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.vehicles.dependencies import get_vehicle_service
from app.modules.history.vehicles.service import VehicleService
from app.modules.owner.privacy.repository import PrivacyRepository
from app.modules.owner.privacy.schemas import AccountDeletion
from app.modules.owner.privacy.service import PrivacyService
from app.shared.email import EmailSender, get_email_sender
from app.shared.rate_limit import rate_limit
from app.shared.storage import Storage, get_storage

router = APIRouter(
    prefix="/users/me",
    tags=["Privacy"],
)


def get_privacy_service(
    db: AsyncSession = Depends(get_db),
    ownership_service: OwnershipService = Depends(get_ownership_service),
    vehicle_service: VehicleService = Depends(get_vehicle_service),
    storage: Storage = Depends(get_storage),
    email_sender: EmailSender = Depends(get_email_sender),
) -> PrivacyService:

    return PrivacyService(
        repository=PrivacyRepository(db),
        user_repository=UserRepository(db),
        ownership_service=ownership_service,
        vehicle_service=vehicle_service,
        storage=storage,
        email_sender=email_sender,
    )


@router.get(
    "/export",
    summary="Download everything stored about you, as JSON",
    description="Files (receipts, documents) are download links that work "
    "for 7 days.",
    dependencies=[Depends(rate_limit("export", 5, 3600))],
)
async def export_my_data(
    current_user: CurrentUser,
    service: PrivacyService = Depends(get_privacy_service),
):
    data = await service.export(current_user)

    return JSONResponse(
        jsonable_encoder(data),
        headers={"Content-Disposition": 'attachment; filename="car-passport-export.json"'},
    )


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete your account",
    description="Deletes your account and your private data, and vehicles "
    "only you have owned. Records you added to cars that have changed hands "
    "stay with those cars, no longer linked to you. Refused while a Pro plan "
    "is still renewing.",
    dependencies=[Depends(rate_limit("delete-account", 5, 900))],
)
async def delete_my_account(
    data: AccountDeletion,
    current_user: CurrentUser,
    service: PrivacyService = Depends(get_privacy_service),
):
    await service.delete_account(current_user, data.password)
