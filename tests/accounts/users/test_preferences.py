"""Country, locale, time zone, currency and distance-unit preferences."""

from httpx import AsyncClient


async def test_defaults(client: AsyncClient, auth_headers: dict):
    me = (await client.get("/api/v1/users/me", headers=auth_headers)).json()

    assert me["country"] is None
    assert me["locale"] is None
    assert me["timezone"] == "UTC"
    assert me["currency"] is None
    assert me["distance_unit"] == "km"


async def test_update_preferences(client: AsyncClient, auth_headers: dict):
    response = await client.patch(
        "/api/v1/users/me",
        json={
            "country": "pk",
            "locale": "en_pk",
            "timezone": "Asia/Karachi",
            "currency": "pkr",
            "distance_unit": "mi",
        },
        headers=auth_headers,
    )

    assert response.status_code == 200

    body = response.json()

    # Codes come back in their canonical casing.
    assert body["country"] == "PK"
    assert body["locale"] == "en-PK"
    assert body["timezone"] == "Asia/Karachi"
    assert body["currency"] == "PKR"
    assert body["distance_unit"] == "mi"

    # Only what's sent changes.
    response = await client.patch(
        "/api/v1/users/me",
        json={"country": None},
        headers=auth_headers,
    )

    assert response.json()["country"] is None
    assert response.json()["currency"] == "PKR"


async def test_invalid_preferences_are_rejected(
    client: AsyncClient,
    auth_headers: dict,
):
    response = await client.patch(
        "/api/v1/users/me",
        json={
            "country": "XX",
            "locale": "klingon",
            "timezone": "Mars/Olympus",
            "currency": "ABC",
            "distance_unit": "furlongs",
        },
        headers=auth_headers,
    )

    assert response.status_code == 422

    fields = {detail["field"] for detail in response.json()["error"]["details"]}

    assert fields == {"country", "locale", "timezone", "currency", "distance_unit"}


async def test_timezone_cannot_be_cleared(client: AsyncClient, auth_headers: dict):
    response = await client.patch(
        "/api/v1/users/me",
        json={"timezone": None},
        headers=auth_headers,
    )

    assert response.status_code == 422


async def test_users_cannot_make_themselves_admin(
        client: AsyncClient,
        auth_headers: dict,
):
    """Admin rights come from `scripts/make_admin.py`, never the API."""

    response = await client.patch(
        "/api/v1/users/me",
        json={"is_admin": True, "plan": "pro"},
        headers=auth_headers,
    )

    me = (await client.get("/api/v1/users/me", headers=auth_headers)).json()

    assert response.status_code == 200
    assert me["is_admin"] is False
    assert me["plan"] == "free"
