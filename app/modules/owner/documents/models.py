from datetime import date as date_type
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, new_id, utc_now
from app.shared.due import DueStatus, due_status
from app.shared.file_cleanup import delete_file_with_row


class DocumentKind(StrEnum):
    INSURANCE = "insurance"
    REGISTRATION = "registration"
    INSPECTION = "inspection"
    WARRANTY = "warranty"
    OTHER = "other"


class VehicleDocument(Base, TimestampMixin):
    """A paper that belongs with the car: insurance, registration, MOT…

    Unlike service records, documents are private to whoever uploaded them —
    an insurance policy or registration certificate carries the owner's name
    and address, so it doesn't pass to the next owner with the history.
    """

    __tablename__ = "vehicle_documents"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=new_id,
    )

    vehicle_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "vehicles.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    created_by_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    title: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
    )

    issued_on: Mapped[date_type | None] = mapped_column(
        Date,
        nullable=True,
    )

    expires_on: Mapped[date_type | None] = mapped_column(
        Date,
        nullable=True,
        index=True,
    )

    file_key: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        unique=True,
    )

    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    content_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Filled in by AI from the file (POST .../scan) rather than typed in.
    ai_filled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    # What the owner should double-check. Cleared when they edit the
    # document: they've looked at it.
    ai_warnings: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default="[]",
    )

    @property
    def expiry_status(self) -> DueStatus | None:
        if self.expires_on is None:
            return None

        return due_status(utc_now().date(), due_on=self.expires_on)


# The stored file goes when the row does (see app/shared/file_cleanup.py).
delete_file_with_row(VehicleDocument.__table__)
