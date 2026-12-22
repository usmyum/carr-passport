from datetime import datetime
from uuid import UUID

from app.modules.owner.receipt_scans.models import ReceiptScan
from app.shared.repository import BaseRepository


class ReceiptScanRepository(BaseRepository[ReceiptScan]):
    model = ReceiptScan

    async def count_since(self, user_id: UUID, since: datetime) -> int:
        return await self.count(
            ReceiptScan.user_id == user_id,
            ReceiptScan.created_at >= since,
        )
