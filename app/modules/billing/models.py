from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, new_id, utc_now


class Subscription(Base, TimestampMixin):
    """A user's billing record: their Stripe customer and, while they have
    one, their subscription. One row per user, kept across resubscribing.

    This mirrors Stripe — Stripe is the source of truth and webhooks keep
    this up to date. `users.plan` is what the rest of the app reads.
    """

    __tablename__ = "subscriptions"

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
        unique=True,
    )

    stripe_customer_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
    )

    stripe_subscription_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        unique=True,
    )

    # Stripe's status: active, past_due, canceled, unpaid, incomplete…
    status: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    # "month" or "year"
    interval: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )


class StripeEvent(Base):
    """Every webhook event already handled. Stripe delivers at least once,
    so the same event can arrive twice — this makes the second a no-op."""

    __tablename__ = "stripe_events"

    id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
    )

    type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
