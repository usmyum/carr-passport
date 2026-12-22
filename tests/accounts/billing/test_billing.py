import json
from dataclasses import replace
from datetime import UTC, datetime
from itertools import count

import pytest
from httpx import AsyncClient

from app.main import app
from app.shared.payments import SubscriptionState, get_payment_provider

MONTHLY = "price_monthly_test"
YEARLY = "price_yearly_test"

_event_ids = count(1)


@pytest.fixture(autouse=True)
def stripe_prices(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "stripe_price_monthly", MONTHLY)
    monkeypatch.setattr(settings, "stripe_price_yearly", YEARLY)


async def send_event(
    client: AsyncClient,
    event_type: str,
    obj: dict,
    event_id: str | None = None,
    signature: str = "valid-signature",
):
    payload = {
        "id": event_id or f"evt_{next(_event_ids)}",
        "type": event_type,
        "data": {"object": obj},
    }

    return await client.post(
        "/api/v1/billing/webhook",
        content=json.dumps(payload),
        headers={"stripe-signature": signature},
    )


def subscription(status: str, price: str = MONTHLY, sub_id: str = "sub_1") -> SubscriptionState:
    return SubscriptionState(
        subscription_id=sub_id,
        customer_id="cus_1",
        status=status,
        price_id=price,
        current_period_end=datetime(2027, 1, 10, tzinfo=UTC),
        cancel_at_period_end=False,
    )


async def plan_of(client: AsyncClient, headers: dict) -> str:
    return (await client.get("/api/v1/users/me", headers=headers)).json()["plan"]


async def subscribe(client, auth_headers, payment_provider, price=MONTHLY) -> None:
    """Checkout, then Stripe confirms it."""

    await client.post("/api/v1/billing/checkout", headers=auth_headers)

    payment_provider.subscriptions["sub_1"] = subscription("active", price)

    response = await send_event(
        client,
        "checkout.session.completed",
        {"subscription": "sub_1", "customer": "cus_1", "client_reference_id": "1"},
    )
    assert response.status_code == 204


async def test_checkout_returns_a_stripe_link(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
):
    monthly = await client.post("/api/v1/billing/checkout", headers=auth_headers)
    yearly = await client.post(
        "/api/v1/billing/checkout",
        json={"interval": "year"},
        headers=auth_headers,
    )

    assert monthly.status_code == 200
    assert monthly.json()["url"] == "https://checkout.stripe.test/cus_1"
    assert yearly.status_code == 200

    # One Stripe customer per user, reused across checkouts.
    assert payment_provider.customers == ["owner@example.com"]
    assert [c["price_id"] for c in payment_provider.checkouts] == [MONTHLY, YEARLY]


async def test_unverified_user_cannot_subscribe(client: AsyncClient):
    signup = await client.post(
        "/api/v1/auth/register",
        json={"email": "new@example.com", "password": "supersecret"},
    )

    response = await client.post(
        "/api/v1/billing/checkout",
        headers={"Authorization": f"Bearer {signup.json()['access_token']}"},
    )

    assert response.status_code == 403


async def test_successful_payment_upgrades_to_pro(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
    outbox,
):
    assert await plan_of(client, auth_headers) == "free"

    await subscribe(client, auth_headers, payment_provider, price=YEARLY)

    assert await plan_of(client, auth_headers) == "pro"

    details = await client.get("/api/v1/billing/subscription", headers=auth_headers)

    assert details.json() == {
        "plan": "pro",
        "status": "active",
        "interval": "year",
        "current_period_end": "2027-01-10T00:00:00Z",
        "cancel_at_period_end": False,
    }

    assert outbox.sent[-1].subject == "Welcome to Car Passport Pro"

    # Pro lifts the scan limit from Step 5.
    usage = await client.get("/api/v1/receipt-scans/usage", headers=auth_headers)

    assert usage.json()["limit"] is None

    # And you can't buy it twice.
    again = await client.post("/api/v1/billing/checkout", headers=auth_headers)

    assert again.status_code == 409


async def test_duplicate_event_is_handled_once(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
    outbox,
):
    await client.post("/api/v1/billing/checkout", headers=auth_headers)
    payment_provider.subscriptions["sub_1"] = subscription("active")
    welcome_before = len(outbox.sent)

    body = {"subscription": "sub_1", "customer": "cus_1", "client_reference_id": "1"}

    first = await send_event(client, "checkout.session.completed", body, event_id="evt_dup")
    second = await send_event(client, "checkout.session.completed", body, event_id="evt_dup")

    assert first.status_code == second.status_code == 204
    assert len(outbox.sent) == welcome_before + 1


async def test_failed_payment_keeps_pro_until_stripe_gives_up(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
    outbox,
):
    await subscribe(client, auth_headers, payment_provider)

    await send_event(client, "invoice.payment_failed", {"customer": "cus_1"})

    assert outbox.sent[-1].subject == "Your Car Passport payment didn't go through"

    payment_provider.subscriptions["sub_1"] = subscription("past_due")
    await send_event(client, "customer.subscription.updated", {"id": "sub_1"})

    assert await plan_of(client, auth_headers) == "pro"

    # Retries exhausted: Stripe cancels.
    payment_provider.subscriptions["sub_1"] = subscription("canceled")
    await send_event(client, "customer.subscription.deleted", {"id": "sub_1"})

    assert await plan_of(client, auth_headers) == "free"
    assert outbox.sent[-1].subject == "Your Car Passport Pro plan has ended"


async def test_cancel_at_period_end_stays_pro_until_then(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
):
    await subscribe(client, auth_headers, payment_provider)

    payment_provider.subscriptions["sub_1"] = replace(
        subscription("active"),
        cancel_at_period_end=True,
    )

    await send_event(client, "customer.subscription.updated", {"id": "sub_1"})

    details = await client.get("/api/v1/billing/subscription", headers=auth_headers)

    assert details.json()["plan"] == "pro"
    assert details.json()["cancel_at_period_end"] is True


async def test_old_subscription_ending_does_not_cancel_a_new_one(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
):
    await subscribe(client, auth_headers, payment_provider)

    # The user resubscribed; a late event about an older subscription arrives.
    payment_provider.subscriptions["sub_old"] = subscription("canceled", sub_id="sub_old")
    await send_event(client, "customer.subscription.deleted", {"id": "sub_old"})

    assert await plan_of(client, auth_headers) == "pro"


async def test_forged_webhook_is_rejected(
    client: AsyncClient,
    auth_headers: dict,
    payment_provider,
):
    await client.post("/api/v1/billing/checkout", headers=auth_headers)
    payment_provider.subscriptions["sub_1"] = subscription("active")

    response = await send_event(
        client,
        "checkout.session.completed",
        {"subscription": "sub_1", "customer": "cus_1", "client_reference_id": "1"},
        signature="forged",
    )

    assert response.status_code == 400
    assert await plan_of(client, auth_headers) == "free"


async def test_portal(client: AsyncClient, auth_headers: dict):
    before = await client.post("/api/v1/billing/portal", headers=auth_headers)

    assert before.status_code == 404

    await client.post("/api/v1/billing/checkout", headers=auth_headers)

    after = await client.post("/api/v1/billing/portal", headers=auth_headers)

    assert after.json()["url"] == "https://billing.stripe.test/cus_1"


async def test_billing_switched_off_without_stripe_keys(
    client: AsyncClient,
    auth_headers: dict,
    monkeypatch,
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "stripe_secret_key", "")
    app.dependency_overrides.pop(get_payment_provider)

    checkout = await client.post("/api/v1/billing/checkout", headers=auth_headers)
    details = await client.get("/api/v1/billing/subscription", headers=auth_headers)

    assert checkout.status_code == 503
    assert details.status_code == 200
    assert details.json()["plan"] == "free"
