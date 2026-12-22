from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.accounts.ai_usage.dependencies import get_ai_allowance_service
from app.modules.accounts.ai_usage.service import AiAllowanceService
from app.modules.accounts.users.dependencies import CurrentUser
from app.modules.history.garages.repository import GarageRepository
from app.modules.history.mileage_logs.dependencies import get_mileage_log_service
from app.modules.history.mileage_logs.service import MileageLogService
from app.modules.history.ownerships.dependencies import get_ownership_service
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.receipts.dependencies import get_receipt_service
from app.modules.history.receipts.service import ReceiptService
from app.modules.history.service_records.dependencies import get_service_record_service
from app.modules.history.service_records.schemas import (
    ServiceRecordCreate,
    ServiceRecordResponse,
)
from app.modules.history.service_records.service import ServiceRecordService
from app.modules.owner.receipt_scans.repository import ReceiptScanRepository
from app.modules.owner.receipt_scans.schemas import ReceiptScanResponse, ScanUsageResponse
from app.modules.owner.receipt_scans.service import ReceiptScanService
from app.shared.ai import ReceiptReader, get_receipt_reader
from app.shared.rate_limit import rate_limit
from app.shared.storage import Storage, get_storage

router = APIRouter(
    prefix="/receipt-scans",
    tags=["Receipt Scans (AI)"],
)


def get_receipt_scan_service(
    db: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    ownership_service: OwnershipService = Depends(get_ownership_service),
    mileage_log_service: MileageLogService = Depends(get_mileage_log_service),
    service_record_service: ServiceRecordService = Depends(
        get_service_record_service
    ),
    receipt_service: ReceiptService = Depends(get_receipt_service),
    allowance_service: AiAllowanceService = Depends(get_ai_allowance_service),
) -> ReceiptScanService:

    return ReceiptScanService(
        repository=ReceiptScanRepository(db),
        storage=storage,
        ownership_service=ownership_service,
        mileage_log_service=mileage_log_service,
        service_record_service=service_record_service,
        receipt_service=receipt_service,
        garage_repository=GarageRepository(db),
        allowance_service=allowance_service,
    )


@router.get(
    "/usage",
    response_model=ScanUsageResponse,
    summary="How many scans you've used this month (use GET /ai/usage)",
    deprecated=True,
)
async def get_scan_usage(
    current_user: CurrentUser,
    service: ReceiptScanService = Depends(get_receipt_scan_service),
):
    allowance = await service.usage(current_user)

    return ScanUsageResponse(
        plan=current_user.plan,
        used=allowance.used,
        limit=allowance.limit,
        resets_at=allowance.resets_at,
    )


@router.post(
    "/vehicle/{vehicle_id}",
    response_model=ReceiptScanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Scan a receipt photo or PDF into a draft service record",
    dependencies=[Depends(rate_limit("receipt_scan", 20, 3600))],
)
async def scan_receipt(
    vehicle_id: UUID,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    reader: ReceiptReader = Depends(get_receipt_reader),
    service: ReceiptScanService = Depends(get_receipt_scan_service),
):
    content = await file.read()

    scan = await service.scan(
        vehicle_id,
        filename=file.filename or "receipt",
        content_type=file.content_type or "application/octet-stream",
        content=content,
        user=current_user,
        reader=reader,
    )

    return ReceiptScanResponse.build(scan)


@router.get(
    "/{scan_id}",
    response_model=ReceiptScanResponse,
    summary="Get a receipt scan and its draft",
)
async def get_receipt_scan(
    scan_id: UUID,
    current_user: CurrentUser,
    service: ReceiptScanService = Depends(get_receipt_scan_service),
):
    return ReceiptScanResponse.build(
        await service.get(scan_id, user_id=current_user.id)
    )


@router.post(
    "/{scan_id}/service-record",
    response_model=ServiceRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save the checked draft as a service record, with the receipt attached",
)
async def create_service_record_from_scan(
    scan_id: UUID,
    data: ServiceRecordCreate,
    current_user: CurrentUser,
    service: ReceiptScanService = Depends(get_receipt_scan_service),
):
    return await service.create_service_record(
        scan_id,
        data,
        user_id=current_user.id,
    )
