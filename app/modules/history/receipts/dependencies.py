"""`get_receipt_service`, shared with `receipt_scans`.

A scanned receipt becomes an ordinary receipt once it's saved as a service
record, so `receipt_scans` attaches it through `ReceiptService`.
"""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.history.receipts.repository import ReceiptRepository
from app.modules.history.receipts.service import ReceiptService
from app.modules.history.service_records.dependencies import get_service_record_service
from app.modules.history.service_records.service import ServiceRecordService
from app.shared.storage import Storage, get_storage


def get_receipt_service(
    db: AsyncSession = Depends(get_db),
    storage: Storage = Depends(get_storage),
    service_record_service: ServiceRecordService = Depends(
        get_service_record_service
    ),
) -> ReceiptService:

    return ReceiptService(
        repository=ReceiptRepository(db),
        service_record_service=service_record_service,
        storage=storage,
    )
