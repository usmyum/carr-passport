from enum import StrEnum
from uuid import UUID

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, new_id


class AiFeature(StrEnum):
    RECEIPT_SCAN = "receipt_scan"
    DOCUMENT_SCAN = "document_scan"
    HISTORY_SUMMARY = "history_summary"


class AiUsage(Base, TimestampMixin):
    """One AI call made for a user: the ledger that monthly allowances are
    counted from, and that costs are worked out from (tokens × price).

    Rows belong to the user, not to what the call was about, so deleting a
    vehicle doesn't hand its scans back.
    """

    __tablename__ = "ai_usage"
    __table_args__ = (
        # "How many AI actions has this user had this month?"
        Index("ix_ai_usage_user_created", "user_id", "created_at"),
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

    feature: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    model: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # NULL for calls made before tokens were recorded.
    input_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    output_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
