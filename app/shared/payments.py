"""Taking payments.

Same shape as `storage.py`, `email.py` and `ai.py`: services depend on the
`PaymentProvider` ABC, `get_payment_provider()` hands out the Stripe one,
and tests swap in a fake — the suite never talks to Stripe.

Stripe hosts the checkout page and the billing portal, so card details
never touch this API. What comes back are webhook events; the provider
verifies their signature and turns subscriptions into plain
`SubscriptionState`s, so nothing above this file imports `stripe`.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

import stripe

from app.core.config import settings
from app.shared.exceptions import (
    BadRequestException,
    PaymentProviderException,
    ServiceUnavailableException,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SubscriptionState:
    subscription_id: str
    customer_id: str
    status: str
    price_id: str | None
    current_period_end: datetime | None
    cancel_at_period_end: bool


@dataclass(frozen=True)
class WebhookEvent:
    id: str
    type: str
    # The event's `data.object` (a checkout session, subscription, invoice…)
    object: dict[str, Any]


class PaymentProvider(ABC):

    @abstractmethod
    async def create_customer(self, email: str, user_id: UUID) -> str:
        """Returns the customer id."""

    @abstractmethod
    async def create_checkout_url(
        self,
        customer_id: str,
        price_id: str,
        user_id: UUID,
        success_url: str,
        cancel_url: str,
    ) -> str: ...

    @abstractmethod
    async def create_portal_url(self, customer_id: str, return_url: str) -> str: ...

    @abstractmethod
    async def get_subscription(self, subscription_id: str) -> SubscriptionState: ...

    @abstractmethod
    def parse_webhook(self, payload: bytes, signature: str | None) -> WebhookEvent:
        """Verify the signature and parse. Raises `BadRequestException` if
        it isn't a genuine event."""


class StripePaymentProvider(PaymentProvider):

    def __init__(self, secret_key: str, webhook_secret: str, automatic_tax: bool):
        self.client = stripe.StripeClient(secret_key)
        self.webhook_secret = webhook_secret
        self.automatic_tax = automatic_tax

    async def create_customer(self, email: str, user_id: UUID) -> str:

        customer = await self._call(
            self.client.v1.customers.create_async(
                params={"email": email, "metadata": {"user_id": str(user_id)}}
            )
        )

        return customer.id

    async def create_checkout_url(
        self,
        customer_id: str,
        price_id: str,
        user_id: UUID,
        success_url: str,
        cancel_url: str,
    ) -> str:

        params: dict[str, Any] = {
            "mode": "subscription",
            "customer": customer_id,
            "line_items": [{"price": price_id, "quantity": 1}],
            # Lets the webhook find our user even before the subscription
            # row knows the customer.
            "client_reference_id": str(user_id),
            "subscription_data": {"metadata": {"user_id": str(user_id)}},
            "allow_promotion_codes": True,
            "success_url": success_url,
            "cancel_url": cancel_url,
        }

        if self.automatic_tax:
            params["automatic_tax"] = {"enabled": True}
            # Tax depends on where the customer is, so Checkout must be
            # allowed to save the address it collects.
            params["customer_update"] = {"address": "auto"}

        session = await self._call(
            self.client.v1.checkout.sessions.create_async(params=params)
        )

        return session.url

    async def create_portal_url(self, customer_id: str, return_url: str) -> str:

        session = await self._call(
            self.client.v1.billing_portal.sessions.create_async(
                params={"customer": customer_id, "return_url": return_url}
            )
        )

        return session.url

    async def get_subscription(self, subscription_id: str) -> SubscriptionState:

        subscription = await self._call(
            self.client.v1.subscriptions.retrieve_async(subscription_id)
        )

        return subscription_state(subscription)

    def parse_webhook(self, payload: bytes, signature: str | None) -> WebhookEvent:

        try:
            event = self.client.construct_event(
                payload,
                signature,
                self.webhook_secret,
            )
        except (ValueError, stripe.SignatureVerificationError) as exc:
            raise BadRequestException("Invalid webhook signature") from exc

        return WebhookEvent(
            id=event.id,
            type=event.type,
            object=event.data.object.to_dict(),
        )

    @staticmethod
    async def _call(awaitable):
        try:
            return await awaitable
        except stripe.StripeError as exc:
            logger.warning("Stripe call failed: %s", exc)
            raise PaymentProviderException(
                "The payment service couldn't handle this right now. Try again shortly."
            ) from exc


def subscription_state(subscription: Any) -> SubscriptionState:
    """A Stripe subscription as plain data. Since API version 2025-03 the
    billing period lives on the subscription *item*, not the subscription."""

    item = subscription["items"]["data"][0] if subscription["items"]["data"] else None
    period_end = item["current_period_end"] if item else None

    return SubscriptionState(
        subscription_id=subscription["id"],
        customer_id=subscription["customer"],
        status=subscription["status"],
        price_id=item["price"]["id"] if item else None,
        current_period_end=(
            datetime.fromtimestamp(period_end, UTC) if period_end else None
        ),
        cancel_at_period_end=bool(subscription["cancel_at_period_end"]),
    )


@lru_cache
def _build_provider(
    secret_key: str,
    webhook_secret: str,
    automatic_tax: bool,
) -> PaymentProvider:

    return StripePaymentProvider(secret_key, webhook_secret, automatic_tax)


def get_payment_provider() -> PaymentProvider:
    """FastAPI dependency. One client per process."""

    if not settings.stripe_secret_key:
        raise ServiceUnavailableException(
            "Billing isn't set up on this server (no STRIPE_SECRET_KEY)"
        )

    return _build_provider(
        settings.stripe_secret_key,
        settings.stripe_webhook_secret,
        settings.stripe_automatic_tax,
    )
