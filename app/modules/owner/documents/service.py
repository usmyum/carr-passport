import re
from datetime import date
from uuid import UUID

from app.modules.accounts.ai_usage.models import AiFeature
from app.modules.accounts.ai_usage.service import AiAllowanceService
from app.modules.accounts.users.models import User
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.vehicles.repository import VehicleRepository
from app.modules.owner.documents.models import DocumentKind, VehicleDocument
from app.modules.owner.documents.repository import DocumentRepository
from app.modules.owner.documents.schemas import DocumentCreate, DocumentUpdate
from app.shared.ai import DocumentExtraction, DocumentReader
from app.shared.exceptions import NotFoundException, ValidationException
from app.shared.storage import Storage, build_object_key, ensure_upload_allowed


def _plate(value: str) -> str:
    """"AB12 CDE", "ab12-cde" and "AB12CDE" are the same plate."""

    return re.sub(r"[^A-Z0-9]", "", value.upper())


class DocumentService:
    """Documents are private to whoever uploaded them (see the model).

    Uploading and editing need the current owner. After a sale the seller
    can still read — and delete — their own old documents.
    """

    def __init__(
        self,
        repository: DocumentRepository,
        ownership_service: OwnershipService,
        storage: Storage,
        vehicle_repository: VehicleRepository,
        allowance_service: AiAllowanceService,
    ):
        self.repository = repository
        self.ownership_service = ownership_service
        self.storage = storage
        self.vehicle_repository = vehicle_repository
        self.allowance_service = allowance_service

    async def upload(
        self,
        vehicle_id: UUID,
        data: DocumentCreate,
        filename: str,
        content_type: str,
        content: bytes,
        user_id: UUID,
    ) -> VehicleDocument:

        await self.ownership_service.require_access(
            vehicle_id,
            user_id,
            write=True,
        )

        self._ensure_dates_make_sense(data.issued_on, data.expires_on)

        ensure_upload_allowed(content_type, len(content))

        return await self._store(
            VehicleDocument(
                vehicle_id=vehicle_id,
                created_by_id=user_id,
                **data.model_dump(),
            ),
            filename,
            content_type,
            content,
        )

    async def scan(
        self,
        vehicle_id: UUID,
        filename: str,
        content_type: str,
        content: bytes,
        user: User,
        reader: DocumentReader,
    ) -> VehicleDocument:
        """Upload a document and let AI fill in its kind, title and dates.

        Saved straight away, unlike a receipt scan: a document is the
        owner's private paperwork, not shared history, and they can edit
        it. What looked off is in `ai_warnings` until they do.
        """

        await self.ownership_service.require_access(
            vehicle_id,
            user.id,
            write=True,
        )

        ensure_upload_allowed(content_type, len(content))

        await self.allowance_service.ensure_available(user)

        result = await reader.read(content, content_type)

        await self.allowance_service.record(
            user,
            AiFeature.DOCUMENT_SCAN,
            result.usage,
        )

        vehicle = await self.vehicle_repository.get_by_id(vehicle_id)

        return await self._store(
            self._document_from(result.output, vehicle.registration_number),
            filename,
            content_type,
            content,
            vehicle_id=vehicle_id,
            created_by_id=user.id,
        )

    async def list_for_vehicle(
        self,
        vehicle_id: UUID,
        user_id: UUID,
    ) -> list[VehicleDocument]:

        await self.ownership_service.require_access(vehicle_id, user_id)

        return await self.repository.list_for_vehicle(vehicle_id, user_id)

    async def get(self, document_id: UUID, user_id: UUID) -> VehicleDocument:

        document = await self.repository.get_by_id(document_id)

        # Someone else's document is as invisible as a missing one.
        if not document or document.created_by_id != user_id:
            raise NotFoundException("Document not found")

        return document

    async def get_download_url(self, document_id: UUID, user_id: UUID) -> str:

        document = await self.get(document_id, user_id)

        return await self.storage.get_url(document.file_key)

    async def update(
        self,
        document_id: UUID,
        data: DocumentUpdate,
        user_id: UUID,
    ) -> VehicleDocument:

        document = await self.get(document_id, user_id)

        await self.ownership_service.require_access(
            document.vehicle_id,
            user_id,
            write=True,
        )

        updates = data.model_dump(exclude_unset=True)

        if "kind" in updates and updates["kind"] is None:
            raise ValidationException("kind cannot be empty")

        self._ensure_dates_make_sense(
            updates.get("issued_on", document.issued_on),
            updates.get("expires_on", document.expires_on),
        )

        for field, value in updates.items():
            setattr(document, field, value)

        # The owner has looked at it and corrected what needed it.
        document.ai_warnings = []

        return await self.repository.save(document)

    async def delete(self, document_id: UUID, user_id: UUID) -> None:

        document = await self.get(document_id, user_id)

        # The file is deleted by the worker once the row is gone
        # (app/shared/file_cleanup.py), so a failed delete never leaves a
        # row pointing at a missing file.
        await self.repository.delete(document)

    async def _store(
        self,
        document: VehicleDocument,
        filename: str,
        content_type: str,
        content: bytes,
        **fields,
    ) -> VehicleDocument:

        key = build_object_key("documents", filename)

        await self.storage.upload(key, content, content_type)

        document.file_key = key
        document.original_filename = filename
        document.content_type = content_type
        document.size_bytes = len(content)

        for field, value in fields.items():
            setattr(document, field, value)

        return await self.repository.create(document)

    @staticmethod
    def _document_from(
        reading: DocumentExtraction,
        registration_number: str | None,
    ) -> VehicleDocument:
        """The model's reading as a document, with a warning for anything
        that doesn't add up. Never refuses: the owner fixes it."""

        warnings = list(reading.warnings)

        if not reading.is_vehicle_document:
            warnings.append("This doesn't look like a vehicle document.")

        def parse(value: str | None, label: str) -> date | None:
            if value is None:
                return None
            try:
                return date.fromisoformat(value)
            except ValueError:
                warnings.append(f"Couldn't understand the {label} date ({value}).")
                return None

        issued_on = parse(reading.issued_on, "issue")
        expires_on = parse(reading.expires_on, "expiry")

        if issued_on and expires_on and expires_on < issued_on:
            warnings.append("The expiry date is before the issue date; check both.")
            expires_on = None

        if (
            reading.registration_number
            and registration_number
            and _plate(reading.registration_number) != _plate(registration_number)
        ):
            warnings.append(
                f"This document is for {reading.registration_number}, but this "
                f"vehicle is {registration_number}."
            )

        return VehicleDocument(
            kind=DocumentKind(reading.kind),
            title=reading.title[:200] if reading.title else None,
            issued_on=issued_on,
            expires_on=expires_on,
            ai_filled=True,
            ai_warnings=warnings,
        )

    @staticmethod
    def _ensure_dates_make_sense(issued_on, expires_on) -> None:

        if issued_on and expires_on and expires_on < issued_on:
            raise ValidationException("expires_on can't be before issued_on")
