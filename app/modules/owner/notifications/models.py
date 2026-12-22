from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, new_id, utc_now


class DueNotification(Base):
    """One email already sent about one due item, so it isn't sent again.

    An item is emailed about once per status (due soon, then overdue) and
    due date/mileage: move the date and it can be emailed about again.
    `item_id` has no foreign key because it points at a reminder or a
    document; a row outliving its item is harmless.
    """

    __tablename__ = "due_notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "item_type",
            "item_id",
            "status",
            "due_key",
            name="uq_due_notifications_item",
        ),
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
        index=True,
    )

    # "reminder" or "document".
    item_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    item_id: Mapped[UUID] = mapped_column(
        nullable=False,
    )

    # "due_soon" or "overdue".
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    # The due date and mileage the email was about, e.g. "2027-01-31|12000".
    due_key: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
