from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.shared.i18n import CountryCode, CurrencyCode, DistanceUnit, Locale, Timezone


class RegisterRequest(BaseModel):
    email: EmailStr

    password: str = Field(
        min_length=8,
        max_length=72,
        description="Max 72 bytes — bcrypt's own limit.",
    )


class LoginRequest(BaseModel):
    email: EmailStr

    password: str = Field(
        min_length=1,
        max_length=72,
    )


class RefreshRequest(BaseModel):
    refresh_token: str


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)

    new_password: str = Field(
        min_length=8,
        max_length=72,
        description="Max 72 bytes — bcrypt's own limit.",
    )


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserUpdate(BaseModel):
    """Preferences. Send only what changes; `null` clears an optional one."""

    country: CountryCode | None = None
    locale: Locale | None = None
    timezone: Timezone | None = None

    currency: CurrencyCode | None = Field(
        default=None,
        description="Used for a service record's cost when it doesn't name one",
    )

    distance_unit: DistanceUnit | None = Field(
        default=None,
        description="How the app shows distances. The API itself is always km.",
    )

    email_reminders: bool | None = Field(
        default=None,
        description="Email me when a reminder or document is coming due",
    )


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str

    email_verified: bool = Field(validation_alias="is_email_verified")

    plan: Literal["free", "pro"]

    is_admin: bool

    country: str | None
    locale: str | None
    timezone: str
    currency: str | None
    distance_unit: DistanceUnit
    email_reminders: bool

    created_at: datetime
    updated_at: datetime
