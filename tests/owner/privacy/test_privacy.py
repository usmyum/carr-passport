"""Exporting your data, and deleting your account (see privacy/service.py
for what deletion keeps and why)."""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.billing.models import Subscription
from app.modules.accounts.users.models import User
from app.modules.history.service_records.models import ServiceRecord
from app.shared.file_cleanup import DeletedFile
from tests.conftest import register_verified

PDF = ("policy.pdf", b"%PDF-1.4", "application/pdf")


async def delete_account(client: AsyncClient, headers: dict, password="supersecret"):
    return await client.request(
        "DELETE",
        "/api/v1/users/me",
        json={"password": password},
        headers=headers,
    )


async def test_export_has_your_data_and_no_secrets(
        client: AsyncClient,
        vehicle: dict,
        service_record: dict,
        auth_headers: dict,
):
    await client.post(
        f"/api/v1/documents/vehicle/{vehicle['id']}",
        data={"kind": "insurance"},
        files={"file": PDF},
        headers=auth_headers,
    )

    response = await client.get("/api/v1/users/me/export", headers=auth_headers)

    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]

    data = response.json()

    assert data["account"]["email"] == "owner@example.com"
    assert "password_hash" not in data["account"]
    assert [v["vin"] for v in data["vehicles"]] == [vehicle["vin"]]
    assert data["vehicles"][0]["make"] == "Toyota"
    assert [r["id"] for r in data["service_records"]] == [service_record["id"]]

    [document] = data["documents"]

    assert document["download_url"].startswith("http")
    assert "file_key" not in document


async def test_wrong_password_deletes_nothing(
        client: AsyncClient,
        auth_headers: dict,
):
    response = await delete_account(client, auth_headers, password="wrong")

    assert response.status_code == 403
    assert (await client.get("/api/v1/users/me", headers=auth_headers)).status_code == 200


async def test_deleting_removes_the_account_and_cars_only_you_owned(
        client: AsyncClient,
        db: AsyncSession,
        outbox,
        vehicle: dict,
        auth_headers: dict,
):
    await client.post(
        f"/api/v1/documents/vehicle/{vehicle['id']}",
        data={"kind": "insurance"},
        files={"file": PDF},
        headers=auth_headers,
    )

    response = await delete_account(client, auth_headers)

    assert response.status_code == 204
    assert await db.scalar(select(User).where(User.email == "owner@example.com")) is None

    # The car and its files go too.
    assert len((await db.scalars(select(DeletedFile))).all()) == 1

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "supersecret"},
    )

    assert login.status_code == 401
    assert outbox.sent[-1].subject == "Your Car Passport account has been deleted"


async def test_records_on_a_sold_car_stay_with_it_anonymised(
        client: AsyncClient,
        db: AsyncSession,
        vehicle: dict,
        service_record: dict,
        auth_headers: dict,
        other_headers: dict,
        sell_vehicle,
):
    await sell_vehicle()

    assert (await delete_account(client, auth_headers)).status_code == 204

    # The buyer still has the seller's record, now without an author.
    records = await client.get(
        f"/api/v1/service-records/vehicle/{vehicle['id']}",
        headers=other_headers,
    )

    assert [r["id"] for r in records.json()["items"]] == [service_record["id"]]

    record = await db.get(ServiceRecord, service_record["id"])
    await db.refresh(record)

    assert record.created_by_id is None

    # And buyers still see two owners.
    link = await client.post(
        f"/api/v1/shares/vehicle/{vehicle['id']}",
        headers=other_headers,
    )
    public = await client.get(f"/api/v1/public/history/{link.json()['token']}")

    assert public.json()["vehicle"]["owner_count"] == 2


async def test_a_car_with_earlier_owners_is_left_for_the_next_to_take_over(
        client: AsyncClient,
        vehicle: dict,
        vehicle_model: dict,
        service_record: dict,
        auth_headers: dict,
        other_headers: dict,
        sell_vehicle,
        outbox,
):
    await sell_vehicle()

    # The buyer deletes their account while owning it.
    assert (await delete_account(client, other_headers)).status_code == 204

    # Someone registers the VIN: they get the car and its history.
    tokens = await register_verified(client, outbox, "third@example.com")
    third = {"Authorization": f"Bearer {tokens['access_token']}"}

    taken = await client.post(
        "/api/v1/vehicles",
        json={"model_id": vehicle_model["id"], "year": 2019, "vin": vehicle["vin"]},
        headers=third,
    )

    assert taken.status_code == 201
    assert taken.json()["id"] == vehicle["id"]

    records = await client.get(
        f"/api/v1/service-records/vehicle/{vehicle['id']}",
        headers=third,
    )

    assert [r["id"] for r in records.json()["items"]] == [service_record["id"]]


async def test_a_renewing_pro_plan_blocks_deletion(
        client: AsyncClient,
        db: AsyncSession,
        user: dict,
        auth_headers: dict,
):
    owner = await db.scalar(select(User).where(User.email == "owner@example.com"))
    db.add(
        Subscription(
            user_id=owner.id,
            stripe_customer_id="cus_1",
            stripe_subscription_id="sub_1",
            status="active",
        )
    )
    await db.commit()

    response = await delete_account(client, auth_headers)

    assert response.status_code == 409
    assert "Cancel it" in response.json()["error"]["message"]
