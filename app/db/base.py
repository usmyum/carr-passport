from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import DateTime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from uuid6 import uuid7


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id() -> UUID:
    """Primary keys are UUIDv7: unguessable in URLs (no counting our cars
    from `/vehicles/42`), and time-ordered, so new rows land at the end of
    the index like an auto-increment would."""

    return uuid7()


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    """`created_at` / `updated_at` for every table that wants them.

    Mixed in rather than put on `Base` so pure join tables can opt out.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
