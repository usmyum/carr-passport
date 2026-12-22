from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, new_id, utc_now
from app.shared.i18n import DistanceUnit


class UserPlan(StrEnum):
    FREE = "free"
    PRO = "pro"


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=new_id,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # NULL until the user clicks the link in their verification email.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Set by billing later (Stripe); decides paid-feature allowances.
    plan: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=UserPlan.FREE,
        server_default=UserPlan.FREE,
    )

    # Staff who look after shared reference data (the make/model catalog,
    # the garage directory). Granted with `scripts/make_admin.py`, never
    # through the API.
    is_admin: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    # Preferences — all optional except where a safe default exists.
    # ISO 3166-1 alpha-2, e.g. "GB".
    country: Mapped[str | None] = mapped_column(
        String(2),
        nullable=True,
    )

    # BCP 47, e.g. "en-GB". Clients use it for language and formatting.
    locale: Mapped[str | None] = mapped_column(
        String(35),
        nullable=True,
    )

    # IANA, e.g. "Europe/London". Times are stored in UTC; this is for
    # showing them (and, later, sending reminders at a sensible hour).
    timezone: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="UTC",
        server_default="UTC",
    )

    # ISO 4217. A new service record's cost is in this currency unless
    # the record says otherwise.
    currency: Mapped[str | None] = mapped_column(
        String(3),
        nullable=True,
    )

    # Display only — the API always speaks km.
    distance_unit: Mapped[str] = mapped_column(
        String(2),
        nullable=False,
        default=DistanceUnit.KM,
        server_default=DistanceUnit.KM,
    )

    # Emails about reminders and documents coming due. On by default;
    # nothing else (account emails aside) is ever sent.
    email_reminders: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )

    @property
    def is_email_verified(self) -> bool:
        return self.email_verified_at is not None


class RefreshToken(Base):
    """One issued refresh token, so it can be used once and revoked.

    Each refresh swaps the presented token for a new one in the same
    `family_id` (one family = one login). Presenting an already-used token
    means it was copied, so the whole family is revoked: the thief and the
    real user are both logged out, and the real user logs in again.
    """

    __tablename__ = "refresh_tokens"

    # The JWT's `jti` claim.
    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    family_id: Mapped[str] = mapped_column(
        String(36),
        nullable=False,
        index=True,
    )

    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    # Set when the token is used (rotated), on logout, or on password reset.
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class OneTimeTokenPurpose(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"


class OneTimeToken(Base):
    """The token behind an emailed link. Only its SHA-256 hash is stored."""

    __tablename__ = "one_time_tokens"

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

    purpose: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    token_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
