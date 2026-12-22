from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, new_id
from app.shared.file_cleanup import delete_file_with_row


class ReceiptScan(Base, TimestampMixin):
    """One receipt read by AI, and the draft service record made from it.

    Rows are also the usage log for plan limits: scans this month are
    counted from here, which is why there's no endpoint to delete one.
    """

    __tablename__ = "receipt_scans"

    __table_args__ = (
        # "How many scans has this user made this month?"
        Index("ix_receipt_scans_user_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=new_id,
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    vehicle_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "vehicles.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    # Cleared when the scan is saved (the file becomes the receipt's), or
    # when an unsaved scan's file is deleted after `UNUSED_SCAN_FILE_DAYS`.
    # The row stays either way: it's the usage log.
    file_key: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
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

    # Which model read it — drafts from different models aren't comparable.
    model: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # Exactly what the model returned, kept for debugging and for
    # re-deriving drafts if the rules in `build_draft` change.
    extraction: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    # The cleaned-up draft and the warnings shown to the owner.
    draft: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    warnings: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
    )

    # Set once the owner saves the draft as a service record.
    service_record_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "service_records.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


# The stored file goes when the row does (see app/shared/file_cleanup.py).
delete_file_with_row(ReceiptScan.__table__)
