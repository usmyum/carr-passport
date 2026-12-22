"""The checks shown with every shared history, and the optional AI summary."""

from datetime import date

from httpx import AsyncClient

from app.modules.owner.shares.checks import check_history
from app.modules.owner.shares.schemas import PublicMileageReading, PublicServiceRecord


def record(day: str, receipts: int = 0, garage: str | None = None) -> PublicServiceRecord:
    return PublicServiceRecord(
        service_date=date.fromisoformat(day),
        odometer_reading=None,
        service_type=None,
        description="Service",
        cost=None,
        currency=None,
        garage=garage,
        receipt_count=receipts,
    )


def reading(day: str, km: int) -> PublicMileageReading:
    return PublicMileageReading(recorded_on=date.fromisoformat(day), odometer=km)


# ---- checks (plain code) -------------------------------------------------------

def test_checks_point_out_gaps_and_counts():
    checks = check_history(
        # Newest first, as the public history lists them.
        [record("2026-03-01", receipts=1, garage="Joe's"), record("2023-01-15")],
        [reading("2023-01-15", 40_000), reading("2026-03-01", 70_000)],
        today=date(2026, 6, 1),
    )

    assert checks.record_count == 2
    assert checks.first_service == date(2023, 1, 15)
    assert checks.last_service == date(2026, 3, 1)
    assert (checks.records_with_receipts, checks.records_with_garage) == (1, 1)
    assert checks.average_km_per_year == 9_597  # 30,000 km over 1,141 days
    assert checks.flags == [
        "No service records between Jan 2023 and Mar 2026 (38 months).",
    ]


def test_checks_flag_an_old_history_without_receipts_and_a_falling_odometer():
    checks = check_history(
        [record("2024-01-10")],
        [reading("2024-01-10", 80_000), reading("2024-03-01", 79_000)],
        today=date(2026, 6, 1),
    )

    assert checks.flags == [
        "The last service record is 29 months old.",
        "The odometer went down from 80,000 km (2024-01-10) to 79,000 km (2024-03-01).",
        "None of the records has a receipt attached.",
    ]
    # Under six months of readings: no yearly average.
    assert checks.average_km_per_year is None


def test_no_records():
    checks = check_history([], [], today=date(2026, 6, 1))

    assert checks.flags == ["No service records yet."]
    assert checks.first_service is None


# ---- the AI summary --------------------------------------------------------------

async def make_link(client: AsyncClient, vehicle: dict, headers: dict) -> dict:
    await client.post(
        f"/api/v1/service-records/vehicle/{vehicle['id']}",
        json={"service_date": "2026-02-10", "description": "Oil change"},
        headers=headers,
    )
    response = await client.post(
        f"/api/v1/shares/vehicle/{vehicle['id']}",
        headers=headers,
    )
    return response.json()


async def test_every_shared_history_has_checks_and_no_summary_by_default(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
):
    link = await make_link(client, vehicle, auth_headers)

    body = (await client.get(f"/api/v1/public/history/{link['token']}")).json()

    assert body["checks"]["record_count"] == 1
    assert body["checks"]["flags"] == ["None of the records has a receipt attached."]
    assert body["summary"] is None


async def test_owner_adds_an_ai_summary_the_buyer_sees(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        history_summarizer,
):
    await client.patch("/api/v1/users/me", json={"locale": "ur-PK"}, headers=auth_headers)
    link = await make_link(client, vehicle, auth_headers)

    response = await client.post(
        f"/api/v1/shares/{link['id']}/summary",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["summary"] == "A summary of 1 records."

    # The model saw the buyer's view minus identifiers, in the owner's language.
    [(facts, language)] = history_summarizer.calls

    assert language == "ur-PK"
    assert "vin" not in facts["vehicle"]
    assert "registration_number" not in facts["vehicle"]
    assert facts["checks"]["record_count"] == 1
    assert "owner@example.com" not in str(facts)

    public = (await client.get(f"/api/v1/public/history/{link['token']}")).json()

    assert public["summary"]["text"] == "A summary of 1 records."
    assert "Written by AI" in public["summary"]["note"]

    pdf = await client.get(f"/api/v1/public/history/{link['token']}/pdf")

    assert pdf.status_code == 200

    usage = (await client.get("/api/v1/ai/usage", headers=auth_headers)).json()

    assert usage["by_feature"] == {"history_summary": 1}

    # Removable, not editable.
    removed = await client.delete(
        f"/api/v1/shares/{link['id']}/summary",
        headers=auth_headers,
    )

    assert removed.status_code == 204
    public = (await client.get(f"/api/v1/public/history/{link['token']}")).json()
    assert public["summary"] is None


async def test_only_the_link_owner_can_summarize(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        other_headers: dict,
        history_summarizer,
):
    link = await make_link(client, vehicle, auth_headers)

    response = await client.post(
        f"/api/v1/shares/{link['id']}/summary",
        headers=other_headers,
    )

    assert response.status_code == 404
    assert history_summarizer.calls == []
