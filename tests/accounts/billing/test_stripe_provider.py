"""`StripePaymentProvider` without the network: webhook signatures (signed
here exactly as Stripe signs them) and reading a subscription."""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime

import pytest

from app.shared.exceptions import BadRequestException
from app.shared.payments import StripePaymentProvider, subscription_state

SECRET = "whsec_test_secret"


def stripe_signature(payload: bytes, secret: str = SECRET) -> str:
    timestamp = int(time.time())
    signed = f"{timestamp}.".encode() + payload
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()

    return f"t={timestamp},v1={digest}"


PAYLOAD = json.dumps({
    "id": "evt_123",
    "object": "event",
    "type": "customer.subscription.updated",
    "data": {"object": {"id": "sub_123", "object": "subscription"}},
}).encode()


@pytest.fixture
def provider() -> StripePaymentProvider:
    return StripePaymentProvider("sk_test_x", SECRET, automatic_tax=False)


def test_genuine_webhook_is_parsed(provider):
    event = provider.parse_webhook(PAYLOAD, stripe_signature(PAYLOAD))

    assert event.id == "evt_123"
    assert event.type == "customer.subscription.updated"
    assert event.object["id"] == "sub_123"


def test_webhook_signed_with_another_secret_is_rejected(provider):
    with pytest.raises(BadRequestException):
        provider.parse_webhook(PAYLOAD, stripe_signature(PAYLOAD, "whsec_other"))


def test_tampered_webhook_is_rejected(provider):
    signature = stripe_signature(PAYLOAD)
    tampered = PAYLOAD.replace(b"sub_123", b"sub_999")

    with pytest.raises(BadRequestException):
        provider.parse_webhook(tampered, signature)


def test_unsigned_webhook_is_rejected(provider):
    with pytest.raises(BadRequestException):
        provider.parse_webhook(PAYLOAD, None)


def test_subscription_state_reads_the_period_from_the_item():
    state = subscription_state({
        "id": "sub_123",
        "customer": "cus_123",
        "status": "active",
        "cancel_at_period_end": True,
        "items": {
            "data": [
                {"price": {"id": "price_year"}, "current_period_end": 1_799_539_200},
            ]
        },
    })

    assert state.subscription_id == "sub_123"
    assert state.customer_id == "cus_123"
    assert state.price_id == "price_year"
    assert state.current_period_end == datetime.fromtimestamp(1_799_539_200, UTC)
    assert state.cancel_at_period_end is True


@pytest.mark.parametrize("automatic_tax", [False, True])
async def test_checkout_params(automatic_tax):
    from types import SimpleNamespace

    provider = StripePaymentProvider("sk_test_x", SECRET, automatic_tax=automatic_tax)
    captured = {}

    async def fake_create(params):
        captured.update(params)
        return SimpleNamespace(url="https://checkout.stripe.test/s")

    provider.client = SimpleNamespace(
        v1=SimpleNamespace(
            checkout=SimpleNamespace(sessions=SimpleNamespace(create_async=fake_create))
        )
    )

    url = await provider.create_checkout_url(
        "cus_1", "price_month", 7, "https://app/ok", "https://app/cancel"
    )

    assert url == "https://checkout.stripe.test/s"
    assert captured["mode"] == "subscription"
    assert captured["line_items"] == [{"price": "price_month", "quantity": 1}]
    assert captured["client_reference_id"] == "7"
    assert ("automatic_tax" in captured) is automatic_tax
    assert ("customer_update" in captured) is automatic_tax
