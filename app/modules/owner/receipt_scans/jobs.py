"""Background jobs for this domain. Scheduled in `app/worker.py`."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.ai_usage.dependencies import get_ai_allowance_service
from app.modules.history.garages.repository import GarageRepository
from app.modules.history.mileage_logs.dependencies import get_mileage_log_service
from app.modules.history.ownerships.dependencies import get_ownership_service
from app.modules.history.receipts.dependencies import get_receipt_service
from app.modules.history.service_records.dependencies import (
    get_service_record_service,
)
from app.modules.owner.receipt_scans.repository import ReceiptScanRepository
from app.modules.owner.receipt_scans.service import ReceiptScanService
from app.shared.storage import get_storage

logger = logging.getLogger(__name__)


def build_receipt_scan_service(db: AsyncSession) -> ReceiptScanService:
    """The same wiring as the router's dependency, without FastAPI."""

    storage = get_storage()
    ownership_service = get_ownership_service(db)
    mileage_log_service = get_mileage_log_service(db, ownership_service)
    service_record_service = get_service_record_service(
        db,
        ownership_service,
        mileage_log_service,
    )

    return ReceiptScanService(
        repository=ReceiptScanRepository(db),
        storage=storage,
        ownership_service=ownership_service,
        mileage_log_service=mileage_log_service,
        service_record_service=service_record_service,
        receipt_service=get_receipt_service(db, storage, service_record_service),
        garage_repository=GarageRepository(db),
        allowance_service=get_ai_allowance_service(db),
    )


async def release_unused_scan_files(db: AsyncSession) -> None:

    released = await build_receipt_scan_service(db).release_unused_files()

    logger.info("Queued %d unused scan photos for deletion", released)
