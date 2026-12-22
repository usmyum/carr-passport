from uuid import UUID

from app.modules.history.receipts.models import Receipt
from app.modules.history.receipts.repository import ReceiptRepository
from app.modules.history.service_records.service import ServiceRecordService
from app.shared.exceptions import NotFoundException
from app.shared.storage import Storage, build_object_key, ensure_upload_allowed


class ReceiptService:

    def __init__(
        self,
        repository: ReceiptRepository,
        service_record_service: ServiceRecordService,
        storage: Storage,
    ):
        self.repository = repository
        self.service_record_service = service_record_service
        self.storage = storage

    async def upload(
        self,
        service_record_id: UUID,
        filename: str,
        content_type: str,
        content: bytes,
        user_id: UUID,
    ) -> Receipt:

        # Attaching a receipt changes the record, so it follows the record's
        # edit rules: current owner, and only records they added.
        await self.service_record_service.get_editable(
            service_record_id,
            user_id,
        )

        ensure_upload_allowed(content_type, len(content))

        key = build_object_key("receipts", filename)

        await self.storage.upload(key, content, content_type)

        receipt = Receipt(
            service_record_id=service_record_id,
            file_key=key,
            original_filename=filename,
            content_type=content_type,
            size_bytes=len(content),
        )

        return await self.repository.create(receipt)

    async def attach_stored_file(
        self,
        service_record_id: UUID,
        file_key: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        user_id: UUID,
    ) -> Receipt:
        """Attach a file that's already in storage (a scanned receipt), on
        the same terms as an upload."""

        await self.service_record_service.get_editable(
            service_record_id,
            user_id,
        )

        receipt = Receipt(
            service_record_id=service_record_id,
            file_key=file_key,
            original_filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
        )

        return await self.repository.create(receipt)

    async def list_for_service_record(
        self,
        service_record_id: UUID,
        user_id: UUID,
    ) -> list[Receipt]:

        await self.service_record_service.get(service_record_id, user_id)

        return await self.repository.get_for_service_record(
            service_record_id
        )

    async def get_download_url(
        self,
        receipt_id: UUID,
        user_id: UUID,
    ) -> str:

        receipt = await self._get_receipt(receipt_id)

        await self.service_record_service.get(
            receipt.service_record_id,
            user_id,
        )

        return await self.storage.get_url(receipt.file_key)

    async def delete(self, receipt_id: UUID, user_id: UUID) -> None:

        receipt = await self._get_receipt(receipt_id)

        await self.service_record_service.get_editable(
            receipt.service_record_id,
            user_id,
        )

        # The file is deleted by the worker once the row is gone
        # (app/shared/file_cleanup.py), so a failed delete never leaves a
        # row pointing at a missing file.
        await self.repository.delete(receipt)

    async def _get_receipt(self, receipt_id: UUID) -> Receipt:
        """Load a receipt. Callers check access via its service record —
        a record you can't see gives the same 404 as a missing receipt."""

        receipt = await self.repository.get_by_id(receipt_id)

        if not receipt:
            raise NotFoundException("Receipt not found")

        return receipt
