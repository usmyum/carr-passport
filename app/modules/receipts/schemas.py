from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ReceiptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    service_record_id: UUID
    original_filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    updated_at: datetime


class ReceiptDownloadUrlResponse(BaseModel):
    url: str
