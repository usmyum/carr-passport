"""One monthly AI allowance, shared by every AI feature."""

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.accounts.ai_usage.dependencies import get_ai_allowance_service
from app.modules.accounts.ai_usage.models import AiUsage
from app.modules.accounts.users.models import User, UserPlan

PHOTO = ("receipt.jpg", b"\xff\xd8\xff fake jpeg", "image/jpeg")


async def scan(client: AsyncClient, vehicle: dict, headers: dict):
    return await client.post(
        f"/api/v1/receipt-scans/vehicle/{vehicle['id']}",
        files={"file": PHOTO},
        headers=headers,
    )


async def test_each_ai_call_is_recorded_with_its_tokens(
        client: AsyncClient,
        db: AsyncSession,
        vehicle: dict,
        auth_headers: dict,
):
    await scan(client, vehicle, auth_headers)

    usage = (await client.get("/api/v1/ai/usage", headers=auth_headers)).json()

    assert usage["plan"] == "free"
    assert usage["used"] == 1
    assert usage["limit"] == settings.free_ai_actions_per_month
    assert usage["by_feature"] == {"receipt_scan": 1}

    row = await db.scalar(select(AiUsage))

    assert (row.feature, row.model) == ("receipt_scan", "fake-reader")
    assert (row.input_tokens, row.output_tokens) == (1_500, 300)


async def test_deleting_the_vehicle_doesnt_give_scans_back(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
):
    await scan(client, vehicle, auth_headers)
    await client.delete(f"/api/v1/vehicles/{vehicle['id']}", headers=auth_headers)

    usage = (await client.get("/api/v1/ai/usage", headers=auth_headers)).json()

    assert usage["used"] == 1


async def test_pro_is_unlimited_unless_a_fair_use_cap_is_set(
        client: AsyncClient,
        db: AsyncSession,
        vehicle: dict,
        auth_headers: dict,
        monkeypatch,
):
    await db.execute(
        update(User).where(User.email == "owner@example.com").values(plan=UserPlan.PRO)
    )
    await db.commit()

    usage = (await client.get("/api/v1/ai/usage", headers=auth_headers)).json()
    assert usage["limit"] is None

    monkeypatch.setattr(settings, "pro_ai_actions_per_month", 1)

    assert (await scan(client, vehicle, auth_headers)).status_code == 201

    over = await scan(client, vehicle, auth_headers)

    assert over.status_code == 402
    assert "this month's 1 AI actions" in over.json()["error"]["message"]


async def test_ai_usage_needs_login(client: AsyncClient):
    response = await client.get("/api/v1/ai/usage")

    assert response.status_code == 401


async def test_monthly_totals_for_the_cost_report(
        client: AsyncClient,
        db: AsyncSession,
        vehicle: dict,
        auth_headers: dict,
):
    for _ in range(2):
        await scan(client, vehicle, auth_headers)

    [(month, feature, model, calls, input_tokens, output_tokens)] = (
        await get_ai_allowance_service(db).monthly_totals()
    )

    assert (feature, model, calls) == ("receipt_scan", "fake-reader", 2)
    assert (input_tokens, output_tokens) == (3_000, 600)
