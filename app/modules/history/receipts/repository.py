from uuid import UUID

from app.modules.history.receipts.models import Receipt
from app.shared.repository import BaseRepository


class ReceiptRepository(BaseRepository[Receipt]):
    model = Receipt

    async def get_for_service_record(
        self,
        service_record_id: UUID,
    ) -> list[Receipt]:

        return await self.list(
            Receipt.service_record_id == service_record_id,
            order_by=Receipt.created_at.desc(),
        )
