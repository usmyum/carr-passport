from datetime import date as date_type
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, new_id

if TYPE_CHECKING:
    from app.modules.history.garages.models import Garage
    from app.modules.history.vehicles.models import Vehicle


class ServiceRecord(Base, TimestampMixin):
    __tablename__ = "service_records"

    # A cost means nothing without its currency, and a currency nothing
    # without a cost.
    __table_args__ = (
        CheckConstraint(
            "(cost IS NULL) = (currency IS NULL)",
            name="ck_service_records_cost_has_currency",
        ),
    )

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

    garage_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "garages.id",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )

    # Who added the record. Only they can change it later, so a new owner
    # can't rewrite the previous owner's history. Nullable for records
    # whose author is gone (or, later, records added by a garage).
    created_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )

    service_date: Mapped[date_type] = mapped_column(
        Date,
        nullable=False,
    )

    odometer_reading: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    service_type: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    cost: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    # ISO 4217, e.g. "USD".
    currency: Mapped[str | None] = mapped_column(
        String(3),
        nullable=True,
    )

    vehicle: Mapped["Vehicle"] = relationship(
        "Vehicle",
    )

    garage: Mapped["Garage | None"] = relationship(
        "Garage",
    )
