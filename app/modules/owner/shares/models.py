from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, new_id


class VehicleShare(Base, TimestampMixin):
    """A read-only public link to a vehicle's history, e.g. for a buyer.

    The token is the whole credential (like a "anyone with the link" doc),
    so it's long and random. It's stored as-is rather than hashed so the
    owner can copy the link again later; revoking it is one call.

    A link only works while its creator still owns the car — selling the
    car silently retires every link the seller made.
    """

    __tablename__ = "vehicle_shares"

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

    token: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    view_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    last_viewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # An AI-written summary for the buyer (POST /shares/{id}/summary).
    # Belongs to this link: the owner can regenerate or remove it, never
    # edit it, so the "written by AI" label stays true.
    summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    summary_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
