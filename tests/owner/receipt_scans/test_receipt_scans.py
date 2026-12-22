from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.modules.accounts.users.models import User, UserPlan
from app.shared.ai import get_receipt_reader

PHOTO = ("receipt.jpg", b"\xff\xd8\xff fake jpeg", "image/jpeg")


async def scan(client: AsyncClient, vehicle: dict, headers: dict, file=PHOTO):
    return await client.post(
        f"/api/v1/receipt-scans/vehicle/{vehicle['id']}",
        files={"file": file},
        headers=headers,
    )


async def test_scan_returns_a_draft(
    client: AsyncClient,
    vehicle: dict,
    garage: dict,
    auth_headers: dict,
):
    response = await scan(client, vehicle, auth_headers)

    assert response.status_code == 201

    body = response.json()

    assert body["draft"] == {
        "service_date": "2026-03-14",
        "odometer_reading": 48_250,
        "service_type": "Oil change",
        "description": "Oil and filter change",
        "cost": "89.50",
        "currency": "GBP",
        # "JOE'S AUTO SHOP" on the receipt matched the directory entry.
        "garage_id": garage["id"],
    }
    assert body["garage_name"] == "JOE'S AUTO SHOP"
    assert body["currency"] == "GBP"
    assert [item["amount"] for item in body["line_items"]] == ["52.00", "12.50", "25.00"]
    assert body["warnings"] == []
    assert body["used_at"] is None

    # Nothing is in the history until the owner confirms.
    records = await client.get(
        f"/api/v1/service-records/vehicle/{vehicle['id']}",
        headers=auth_headers,
    )

    assert records.json()["total"] == 0


async def test_saving_the_draft_creates_a_record_with_the_receipt(
    client: AsyncClient,
    vehicle: dict,
    auth_headers: dict,
):
    scanned = (await scan(client, vehicle, auth_headers)).json()

    # The owner fixes the description before saving.
    data = {**scanned["draft"], "description": "Oil + filter (annual service)"}

    saved = await client.post(
        f"/api/v1/receipt-scans/{scanned['id']}/service-record",
        json=data,
        headers=auth_headers,
    )

    assert saved.status_code == 201
    assert saved.json()["description"] == "Oil + filter (annual service)"
    assert saved.json()["cost"] == "89.50"
    assert saved.json()["currency"] == "GBP"

    receipts = await client.get(
        f"/api/v1/receipts/service-record/{saved.json()['id']}",
        headers=auth_headers,
    )

    assert [r["original_filename"] for r in receipts.json()] == ["receipt.jpg"]

    # The odometer went into the mileage log like any other record's.
    car = await client.get(f"/api/v1/vehicles/{vehicle['id']}", headers=auth_headers)

    assert car.json()["current_mileage"] == 48_250

    again = await client.post(
        f"/api/v1/receipt-scans/{scanned['id']}/service-record",
        json=data,
        headers=auth_headers,
    )

    assert again.status_code == 409

    marked = await client.get(
        f"/api/v1/receipt-scans/{scanned['id']}",
        headers=auth_headers,
    )

    assert marked.json()["service_record_id"] == saved.json()["id"]


async def test_odometer_that_contradicts_history_is_flagged(
    client: AsyncClient,
    vehicle: dict,
    auth_headers: dict,
    receipt_reader,
):
    await client.post(
        f"/api/v1/mileage-logs/vehicle/{vehicle['id']}",
        json={"recorded_on": "2026-01-01", "odometer": 60_000},
        headers=auth_headers,
    )

    body = (await scan(client, vehicle, auth_headers)).json()

    assert len(body["warnings"]) == 1
    assert "Check the odometer" in body["warnings"][0]


async def test_unreadable_fields_become_warnings(
    client: AsyncClient,
    vehicle: dict,
    auth_headers: dict,
    receipt_reader,
):
    receipt_reader.result = receipt_reader.result.model_copy(
        update={
            "is_vehicle_receipt": False,
            "service_date": "14/03/2026",
            "summary": None,
            "garage_name": "Somewhere Unknown",
            "warnings": ["Total is smudged"],
        }
    )

    body = (await scan(client, vehicle, auth_headers)).json()

    assert body["draft"]["service_date"] is None
    assert body["draft"]["garage_id"] is None
    # No summary: the line items stand in for a description.
    assert body["draft"]["description"] == "5W-30 oil, 4.5L, Oil filter, Labour"
    assert body["warnings"] == [
        "Total is smudged",
        "This doesn't look like a receipt for vehicle work.",
        "Couldn't understand the date '14/03/2026'.",
    ]


async def test_free_plan_quota(
    client: AsyncClient,
    db: AsyncSession,
    vehicle: dict,
    auth_headers: dict,
    receipt_reader,
    monkeypatch,
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "free_ai_actions_per_month", 2)

    for _ in range(2):
        assert (await scan(client, vehicle, auth_headers)).status_code == 201

    over = await scan(client, vehicle, auth_headers)

    assert over.status_code == 402
    assert over.json()["error"]["code"] == "quota_exceeded"

    # Refused before the AI is called — over-quota scans cost nothing.
    assert len(receipt_reader.calls) == 2

    usage = await client.get("/api/v1/receipt-scans/usage", headers=auth_headers)

    assert usage.json()["plan"] == "free"
    assert usage.json()["used"] == 2
    assert usage.json()["limit"] == 2

    # Upgrading (what billing will do) lifts the limit.
    await db.execute(
        update(User).where(User.email == "owner@example.com").values(plan=UserPlan.PRO)
    )
    await db.commit()

    assert (await scan(client, vehicle, auth_headers)).status_code == 201

    usage = await client.get("/api/v1/receipt-scans/usage", headers=auth_headers)

    assert usage.json()["limit"] is None


async def test_only_the_current_owner_can_scan(
    client: AsyncClient,
    vehicle: dict,
    auth_headers: dict,
    other_headers: dict,
):
    stranger = await scan(client, vehicle, other_headers)

    assert stranger.status_code == 404

    mine = (await scan(client, vehicle, auth_headers)).json()

    peek = await client.get(f"/api/v1/receipt-scans/{mine['id']}", headers=other_headers)

    assert peek.status_code == 404


async def test_unsupported_file_type_is_rejected(
    client: AsyncClient,
    vehicle: dict,
    auth_headers: dict,
    receipt_reader,
):
    response = await scan(
        client,
        vehicle,
        auth_headers,
        file=("x.exe", b"MZ", "application/x-msdownload"),
    )

    assert response.status_code == 422
    assert receipt_reader.calls == []


async def test_scanning_switched_off_without_an_api_key(
    client: AsyncClient,
    vehicle: dict,
    auth_headers: dict,
    monkeypatch,
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "anthropic_api_key", "")
    app.dependency_overrides.pop(get_receipt_reader)

    response = await scan(client, vehicle, auth_headers)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"

    # Everything that doesn't need the AI still works.
    usage = await client.get("/api/v1/receipt-scans/usage", headers=auth_headers)

    assert usage.status_code == 200
