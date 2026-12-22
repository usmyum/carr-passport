from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, new_id

if TYPE_CHECKING:
    from app.modules.catalog.vehicle_models.models import VehicleModel
    from app.modules.history.mileage_logs.models import MileageLog
    from app.modules.history.ownerships.models import VehicleOwnership


class Vehicle(Base, TimestampMixin):
    __tablename__ = "vehicles"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=new_id,
    )

    model_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "models.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    year: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # The vehicle's identity: its history follows the VIN from owner to
    # owner. Free-form up to 50 chars, not strict 17-char ISO VINs, because
    # older cars and Japanese imports carry chassis numbers instead.
    vin: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        unique=True,
        index=True,
    )

    registration_number: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True,
    )

    # Where the plate was issued (ISO 3166-1 alpha-2). A plate alone isn't
    # unique worldwide; plate + country is.
    registration_country: Mapped[str | None] = mapped_column(
        String(2),
        nullable=True,
    )

    # The latest mileage log reading — kept in sync by `MileageLogService`.
    current_mileage: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # One-way: the catalog doesn't know which vehicles use a model (and
    # can't import `history`). Deleting a model in use is blocked by the
    # FK's ON DELETE RESTRICT.
    model: Mapped["VehicleModel"] = relationship(
        "VehicleModel",
    )

    # Who owns (and has owned) this vehicle lives in `ownerships`. Mapped
    # here only so a new vehicle and its first owner are saved together.
    # passive_deletes: the DB's ON DELETE CASCADE clears these, and nothing
    # is lazy-loaded (which would raise under an async session).
    ownerships: Mapped[list["VehicleOwnership"]] = relationship(
        "VehicleOwnership",
        passive_deletes=True,
        lazy="raise",
    )

    # Mapped only so the first odometer reading is saved with a new vehicle.
    mileage_logs: Mapped[list["MileageLog"]] = relationship(
        "MileageLog",
        passive_deletes=True,
        lazy="raise",
    )
