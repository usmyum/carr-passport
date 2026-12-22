from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from app.db.base import utc_now
from app.modules.accounts.users.models import User, UserPlan
from app.modules.history.garages.repository import GarageRepository
from app.modules.history.mileage_logs.service import MileageLogService
from app.modules.history.ownerships.service import OwnershipService
from app.modules.history.receipts.service import ReceiptService
from app.modules.history.service_records.models import ServiceRecord
from app.modules.history.service_records.schemas import ServiceRecordCreate
from app.modules.history.service_records.service import ServiceRecordService
from app.modules.owner.receipt_scans.models import ReceiptScan
from app.modules.owner.receipt_scans.repository import ReceiptScanRepository
from app.modules.owner.receipt_scans.schemas import ServiceRecordDraft, to_money
from app.shared.ai import ReceiptExtraction, ReceiptReader
from app.shared.exceptions import (
    ConflictException,
    NotFoundException,
    PaymentRequiredException,
    ValidationException,
)
from app.shared.i18n import is_currency
from app.shared.storage import Storage, build_object_key, ensure_upload_allowed

# An unsaved scan's photo is kept this long, then deleted. Saving it as a
# record after that means scanning again.
UNUSED_SCAN_FILE_DAYS = 30


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start(now: datetime) -> datetime:
    start = month_start(now)

    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)

    return start.replace(month=start.month + 1)


class ReceiptScanService:
    """Photo of a receipt in, draft service record out.

    Nothing is saved as history until the owner checks the draft and calls
    `create_service_record` — AI can misread, and the history is only worth
    something if it's right.
    """

    def __init__(
        self,
        repository: ReceiptScanRepository,
        storage: Storage,
        ownership_service: OwnershipService,
        mileage_log_service: MileageLogService,
        service_record_service: ServiceRecordService,
        receipt_service: ReceiptService,
        garage_repository: GarageRepository,
        free_scans_per_month: int,
    ):
        self.repository = repository
        self.storage = storage
        self.ownership_service = ownership_service
        self.mileage_log_service = mileage_log_service
        self.service_record_service = service_record_service
        self.receipt_service = receipt_service
        self.garage_repository = garage_repository
        self.free_scans_per_month = free_scans_per_month

    async def scan(
        self,
        vehicle_id: UUID,
        filename: str,
        content_type: str,
        content: bytes,
        user: User,
        reader: ReceiptReader,
    ) -> ReceiptScan:
        """`reader` is passed per call rather than held by the service:
        only scanning needs the AI, so everything else here keeps working
        when it's switched off."""

        await self.ownership_service.require_access(
            vehicle_id,
            user.id,
            write=True,
        )

        ensure_upload_allowed(content_type, len(content))

        await self._ensure_quota(user)

        # Read first, store after: a failed read leaves no orphaned file
        # and doesn't count against the allowance.
        extraction = await reader.read(content, content_type)

        draft, warnings = await self._build_draft(vehicle_id, extraction)

        key = build_object_key("receipts", filename)

        await self.storage.upload(key, content, content_type)

        scan = ReceiptScan(
            user_id=user.id,
            vehicle_id=vehicle_id,
            file_key=key,
            original_filename=filename,
            content_type=content_type,
            size_bytes=len(content),
            model=reader.model_name,
            extraction=extraction.model_dump(mode="json"),
            draft=draft.model_dump(mode="json"),
            warnings=warnings,
        )

        return await self.repository.create(scan)

    async def get(self, scan_id: UUID, user_id: UUID) -> ReceiptScan:

        scan = await self.repository.get_by_id(scan_id)

        if not scan or scan.user_id != user_id:
            raise NotFoundException("Receipt scan not found")

        return scan

    async def create_service_record(
        self,
        scan_id: UUID,
        data: ServiceRecordCreate,
        user_id: UUID,
    ) -> ServiceRecord:
        """Save the (owner-checked) draft as a record, with the scanned
        file attached as its receipt."""

        scan = await self.get(scan_id, user_id)

        if scan.used_at is not None:
            raise ConflictException("This scan has already been saved as a record")

        if scan.file_key is None:
            raise ConflictException(
                f"Unsaved scans are kept for {UNUSED_SCAN_FILE_DAYS} days and "
                "this one has expired. Scan the receipt again."
            )

        # Runs every normal check: current owner, garage exists, odometer
        # consistent with the history.
        record = await self.service_record_service.create(
            scan.vehicle_id,
            data,
            user_id,
        )

        await self.receipt_service.attach_stored_file(
            record.id,
            file_key=scan.file_key,
            filename=scan.original_filename,
            content_type=scan.content_type,
            size_bytes=scan.size_bytes,
            user_id=user_id,
        )

        scan.used_at = utc_now()
        scan.service_record_id = record.id
        # The file is the receipt's now: deleting the receipt deletes it.
        scan.file_key = None
        await self.repository.save(scan)

        return record

    async def release_unused_files(self) -> int:
        """Delete the photos of scans nobody saved (a background job)."""

        return await self.repository.release_unused_files(
            utc_now() - timedelta(days=UNUSED_SCAN_FILE_DAYS)
        )

    async def usage(self, user: User) -> tuple[int, int | None, datetime]:
        """(scans this month, limit or None for unlimited, when it resets)."""

        now = datetime.now(UTC)
        used = await self.repository.count_since(user.id, month_start(now))

        return used, self._limit_for(user), next_month_start(now)

    async def _ensure_quota(self, user: User) -> None:

        used, limit, resets_at = await self.usage(user)

        if limit is not None and used >= limit:
            raise PaymentRequiredException(
                f"You've used your {limit} free receipt scans this month. "
                f"Upgrade to Pro for unlimited scans, or wait until "
                f"{resets_at.day} {resets_at:%B}."
            )

    def _limit_for(self, user: User) -> int | None:
        return None if user.plan == UserPlan.PRO else self.free_scans_per_month

    async def _build_draft(
        self,
        vehicle_id: UUID,
        extraction: ReceiptExtraction,
    ) -> tuple[ServiceRecordDraft, list[str]]:
        """Turn the model's raw reading into form fields, adding a warning
        for anything that doesn't add up."""

        warnings = list(extraction.warnings)

        if not extraction.is_vehicle_receipt:
            warnings.append("This doesn't look like a receipt for vehicle work.")

        service_date = self._parse_date(extraction.service_date, warnings)

        odometer = extraction.odometer_km
        if odometer is not None and odometer < 0:
            odometer = None

        currency = (extraction.currency or "").strip().upper() or None
        if currency is not None and not is_currency(currency):
            warnings.append(f"Couldn't understand the currency {extraction.currency!r}.")
            currency = None

        garage_id = None
        if extraction.garage_name:
            garage = await self.garage_repository.find_by_name_ignoring_case(
                extraction.garage_name
            )
            garage_id = garage.id if garage else None

        description = extraction.summary or ", ".join(
            item.description for item in extraction.line_items
        )

        if odometer is not None and service_date is not None:
            try:
                await self.mileage_log_service.validate_reading(
                    vehicle_id,
                    service_date,
                    odometer,
                )
            except ValidationException as exc:
                warnings.append(f"{exc.detail}. Check the odometer before saving.")

        draft = ServiceRecordDraft(
            service_date=service_date,
            odometer_reading=odometer,
            service_type=(
                extraction.service_type[:100] if extraction.service_type else None
            ),
            description=description or None,
            cost=to_money(extraction.total),
            currency=currency,
            garage_id=garage_id,
        )

        return draft, warnings

    @staticmethod
    def _parse_date(value: str | None, warnings: list[str]) -> date | None:

        if not value:
            return None

        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            warnings.append(f"Couldn't understand the date {value!r}.")
            return None

        if parsed > utc_now().date():
            warnings.append(f"The date {parsed} is in the future. Check it before saving.")

        return parsed
