from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ServiceRecordDraft(BaseModel):
    """Pre-filled `ServiceRecordCreate` fields. Anything the AI couldn't
    read is null — the owner completes it before saving."""

    service_date: date | None = None
    odometer_reading: int | None = None
    service_type: str | None = None
    description: str | None = None
    cost: Decimal | None = None
    currency: str | None = None
    garage_id: UUID | None = Field(
        default=None,
        description="Set when the garage on the receipt matches one in the directory",
    )


class ScannedLineItem(BaseModel):
    description: str
    amount: Decimal | None


class ReceiptScanResponse(BaseModel):
    id: UUID
    vehicle_id: UUID
    original_filename: str

    draft: ServiceRecordDraft

    is_vehicle_receipt: bool
    garage_name: str | None = Field(description="As printed on the receipt")
    currency: str | None
    line_items: list[ScannedLineItem]

    warnings: list[str] = Field(description="Things to double-check before saving")

    service_record_id: UUID | None = Field(description="Set once saved as a record")
    used_at: datetime | None
    created_at: datetime

    @classmethod
    def build(cls, scan: Any) -> "ReceiptScanResponse":

        extraction = scan.extraction

        return cls(
            id=scan.id,
            vehicle_id=scan.vehicle_id,
            original_filename=scan.original_filename,
            draft=ServiceRecordDraft.model_validate(scan.draft),
            is_vehicle_receipt=extraction["is_vehicle_receipt"],
            garage_name=extraction.get("garage_name"),
            currency=extraction.get("currency"),
            line_items=[
                ScannedLineItem(
                    description=item["description"],
                    amount=to_money(item.get("amount")),
                )
                for item in extraction.get("line_items", [])
            ],
            warnings=scan.warnings,
            service_record_id=scan.service_record_id,
            used_at=scan.used_at,
            created_at=scan.created_at,
        )


class ScanUsageResponse(BaseModel):
    plan: Literal["free", "pro"]
    used: int = Field(description="AI actions this calendar month (UTC), all features")
    limit: int | None = Field(description="null = unlimited")
    resets_at: datetime


def to_money(value: float | None) -> Decimal | None:
    """Model output is a float; money is stored as 2-decimal Decimal."""

    if value is None or value < 0:
        return None

    return Decimal(str(value)).quantize(Decimal("0.01"))
