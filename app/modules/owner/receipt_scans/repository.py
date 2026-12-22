from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.modules.owner.receipt_scans.models import ReceiptScan
from app.shared.file_cleanup import queue_files
from app.shared.repository import BaseRepository


class ReceiptScanRepository(BaseRepository[ReceiptScan]):
    model = ReceiptScan

    async def count_since(self, user_id: UUID, since: datetime) -> int:
        return await self.count(
            ReceiptScan.user_id == user_id,
            ReceiptScan.created_at >= since,
        )

    async def release_unused_files(self, created_before: datetime) -> int:
        """Queue the files of scans never saved as a record and made before
        `created_before` for deletion, and forget their keys. The rows stay:
        they're the usage log."""

        scans = (
            await self.db.scalars(
                select(ReceiptScan)
                .where(
                    ReceiptScan.used_at.is_(None),
                    ReceiptScan.file_key.is_not(None),
                    ReceiptScan.created_at < created_before,
                )
                .with_for_update(skip_locked=True)
            )
        ).all()

        await queue_files(self.db, [scan.file_key for scan in scans])

        for scan in scans:
            scan.file_key = None

        await self.db.commit()

        return len(scans)
