"""Emails about reminders and documents coming due."""

from datetime import UTC, date, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.owner.notifications.jobs import build_due_notification_service
from app.modules.owner.notifications.service import SEND_AT_LOCAL_HOUR
from app.shared.email import Email, EmailSender


def zone_where_it_is(hour: int) -> str:
    """A fixed-offset IANA zone whose local time is `hour` o'clock now."""

    offset = (hour - datetime.now(UTC).hour) % 24
    if offset > 14:
        offset -= 24

    if offset == 0:
        return "Etc/GMT"

    # The Etc/ zones' signs are inverted: Etc/GMT-5 is UTC+5.
    return f"Etc/GMT{'-' if offset > 0 else '+'}{abs(offset)}"


def in_days(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


async def set_preferences(client: AsyncClient, headers: dict, **prefs) -> None:
    response = await client.patch("/api/v1/users/me", json=prefs, headers=headers)
    assert response.status_code == 200


async def add_reminder(client, vehicle, headers, **fields) -> dict:
    response = await client.post(
        f"/api/v1/reminders/vehicle/{vehicle['id']}",
        json={"title": "Oil change", **fields},
        headers=headers,
    )
    return response.json()


async def run(db: AsyncSession, outbox) -> int:
    return await build_due_notification_service(db, outbox).send_due_emails()


async def test_due_items_are_emailed_once(
        client: AsyncClient,
        db: AsyncSession,
        outbox,
        vehicle: dict,
        auth_headers: dict,
):
    await set_preferences(
        client,
        auth_headers,
        timezone=zone_where_it_is(SEND_AT_LOCAL_HOUR),
        distance_unit="mi",
    )
    await add_reminder(
        client,
        vehicle,
        auth_headers,
        due_on=in_days(10),
        due_mileage=16_093,
    )
    await client.post(
        f"/api/v1/documents/vehicle/{vehicle['id']}",
        data={"kind": "insurance", "expires_on": in_days(-1)},
        files={"file": ("policy.pdf", b"%PDF-1.4", "application/pdf")},
        headers=auth_headers,
    )
    outbox.sent.clear()

    assert await run(db, outbox) == 1

    email = outbox.sent[-1]

    assert email.to == "owner@example.com"
    assert email.subject == "2 things need attention on your cars"
    assert "Overdue:\n- Insurance expires: 2019 Toyota Corolla" in email.body
    assert "Coming up:\n- Oil change: 2019 Toyota Corolla" in email.body
    # In the owner's unit.
    assert "at 10,000 mi" in email.body
    assert "/settings" in email.body

    # Nothing new: nothing sent.
    assert await run(db, outbox) == 0


async def test_an_item_is_emailed_again_when_it_becomes_overdue(
        client: AsyncClient,
        db: AsyncSession,
        outbox,
        vehicle: dict,
        auth_headers: dict,
):
    await set_preferences(
        client,
        auth_headers,
        timezone=zone_where_it_is(SEND_AT_LOCAL_HOUR),
    )
    await client.put(
        f"/api/v1/vehicles/{vehicle['id']}",
        json={"current_mileage": 9_500},
        headers=auth_headers,
    )
    await add_reminder(client, vehicle, auth_headers, due_mileage=10_000)

    await run(db, outbox)
    assert outbox.sent[-1].subject.startswith("Coming up: Oil change")

    await client.put(
        f"/api/v1/vehicles/{vehicle['id']}",
        json={"current_mileage": 10_200},
        headers=auth_headers,
    )

    assert await run(db, outbox) == 1
    assert outbox.sent[-1].subject.startswith("Overdue: Oil change")


async def test_only_at_eight_local_time_and_only_if_wanted(
        client: AsyncClient,
        db: AsyncSession,
        outbox,
        vehicle: dict,
        auth_headers: dict,
):
    await add_reminder(client, vehicle, auth_headers, due_on=in_days(3))

    await set_preferences(
        client,
        auth_headers,
        timezone=zone_where_it_is(SEND_AT_LOCAL_HOUR + 1),
    )
    assert await run(db, outbox) == 0

    await set_preferences(
        client,
        auth_headers,
        timezone=zone_where_it_is(SEND_AT_LOCAL_HOUR),
        email_reminders=False,
    )
    assert await run(db, outbox) == 0

    await set_preferences(client, auth_headers, email_reminders=True)
    assert await run(db, outbox) == 1


class FailingSender(EmailSender):
    async def send(self, email: Email) -> None:
        raise ConnectionError("SMTP is down")


async def test_a_failed_send_is_retried_next_time(
        client: AsyncClient,
        db: AsyncSession,
        outbox,
        vehicle: dict,
        auth_headers: dict,
):
    await set_preferences(
        client,
        auth_headers,
        timezone=zone_where_it_is(SEND_AT_LOCAL_HOUR),
    )
    await add_reminder(client, vehicle, auth_headers, due_on=in_days(3))

    assert await run(db, FailingSender()) == 0
    assert await run(db, outbox) == 1


async def test_email_reminders_cannot_be_cleared(
        client: AsyncClient,
        auth_headers: dict,
):
    response = await client.patch(
        "/api/v1/users/me",
        json={"email_reminders": None},
        headers=auth_headers,
    )

    assert response.status_code == 422
