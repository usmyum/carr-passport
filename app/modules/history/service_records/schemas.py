from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.shared.i18n import CurrencyCode


class ServiceRecordCreate(BaseModel):
    garage_id: UUID | None = None

    service_date: date

    odometer_reading: int | None = Field(default=None, ge=0)

    service_type: str | None = Field(default=None, max_length=100)

    description: str = Field(min_length=1)

    cost: Decimal | None = Field(default=None, ge=0)

    currency: CurrencyCode | None = Field(
        default=None,
        description="The cost's currency. Defaults to your preferred currency.",
    )


class ServiceRecordUpdate(BaseModel):
    garage_id: UUID | None = None

    service_date: date | None = None

    odometer_reading: int | None = Field(default=None, ge=0)

    service_type: str | None = Field(default=None, max_length=100)

    description: str | None = Field(default=None, min_length=1)

    cost: Decimal | None = Field(default=None, ge=0)

    currency: CurrencyCode | None = Field(
        default=None,
        description="The cost's currency. Defaults to your preferred currency.",
    )


class ServiceRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vehicle_id: UUID
    garage_id: UUID | None
    service_date: date
    odometer_reading: int | None
    service_type: str | None
    description: str
    cost: Decimal | None
    currency: str | None
    created_at: datetime
    updated_at: datetime
