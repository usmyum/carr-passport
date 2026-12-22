from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.owner.documents.models import DocumentKind
from app.shared.due import DueStatus


class DocumentCreate(BaseModel):
    """The form fields sent alongside the uploaded file."""

    kind: DocumentKind
    title: str | None = Field(default=None, max_length=200)
    issued_on: date | None = None
    expires_on: date | None = None


class DocumentUpdate(BaseModel):
    kind: DocumentKind | None = None
    title: str | None = Field(default=None, max_length=200)
    issued_on: date | None = None
    expires_on: date | None = None


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    vehicle_id: UUID
    kind: DocumentKind
    title: str | None
    issued_on: date | None
    expires_on: date | None

    expiry_status: DueStatus | None = Field(
        description="overdue = expired, due_soon = expires within 30 days; "
        "null when the document doesn't expire",
    )

    ai_filled: bool = Field(description="Fields were read from the file by AI")
    ai_warnings: list[str] = Field(
        description="What to double-check; cleared when the document is edited",
    )

    original_filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    updated_at: datetime


class DocumentDownloadUrlResponse(BaseModel):
    url: str
