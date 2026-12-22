from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CheckoutRequest(BaseModel):
    interval: Literal["month", "year"] = "month"


class RedirectResponse(BaseModel):
    url: str = Field(description="Send the user's browser here (hosted by Stripe)")


class SubscriptionResponse(BaseModel):
    plan: Literal["free", "pro"]

    status: str | None = Field(
        description="Stripe's status (active, past_due, canceled…); null if never subscribed",
    )
    interval: Literal["month", "year"] | None
    current_period_end: datetime | None = Field(
        description="When it renews — or ends, if cancel_at_period_end",
    )
    cancel_at_period_end: bool
