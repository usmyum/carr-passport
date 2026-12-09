from datetime import datetime

from app.modules.receipt_scans.models import ReceiptScan
from app.shared.repository import BaseRepository


class ReceiptScanRepository(BaseRepository[ReceiptScan]):
    model = ReceiptScan

    async def count_since(self, user_id: int, since: datetime) -> int:
        return await self.count(
            ReceiptScan.user_id == user_id,
            ReceiptScan.created_at >= since,
        )
