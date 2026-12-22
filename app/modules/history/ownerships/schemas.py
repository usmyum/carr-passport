from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr


class OwnershipTransferCreate(BaseModel):
    to_email: EmailStr


class OwnershipTransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vehicle_id: UUID
    to_email: str
    status: str
    expires_at: datetime
    completed_at: datetime | None
    created_at: datetime
