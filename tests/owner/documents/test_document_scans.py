"""Uploading a document and letting AI fill it in."""

from httpx import AsyncClient

from app.core.config import settings
from app.main import app
from app.shared.ai import get_document_reader

PHOTO = ("policy.jpg", b"\xff\xd8\xff fake jpeg", "image/jpeg")


async def scan(client: AsyncClient, vehicle: dict, headers: dict):
    return await client.post(
        f"/api/v1/documents/vehicle/{vehicle['id']}/scan",
        files={"file": PHOTO},
        headers=headers,
    )


async def test_scan_fills_in_the_document(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
):
    response = await scan(client, vehicle, auth_headers)

    assert response.status_code == 201

    body = response.json()

    assert body["kind"] == "insurance"
    assert body["title"] == "Aviva car insurance"
    assert body["issued_on"] == "2026-06-01"
    assert body["expires_on"] == "2027-05-31"
    assert body["ai_filled"] is True
    assert body["ai_warnings"] == []
    assert body["original_filename"] == "policy.jpg"

    # It counts against the shared AI allowance.
    usage = (await client.get("/api/v1/ai/usage", headers=auth_headers)).json()

    assert usage["by_feature"] == {"document_scan": 1}


async def test_what_doesnt_add_up_is_flagged_not_refused(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        document_reader,
):
    await client.put(
        f"/api/v1/vehicles/{vehicle['id']}",
        json={"registration_number": "AB12 CDE"},
        headers=auth_headers,
    )
    document_reader.result = document_reader.result.model_copy(
        update={
            "issued_on": "2027-01-01",
            "expires_on": "2026-01-01",
            "registration_number": "XY99ZZZ",
            "warnings": ["Policy number partly hidden"],
        }
    )

    body = (await scan(client, vehicle, auth_headers)).json()

    assert body["expires_on"] is None
    assert body["ai_warnings"] == [
        "Policy number partly hidden",
        "The expiry date is before the issue date; check both.",
        "This document is for XY99ZZZ, but this vehicle is AB12 CDE.",
    ]

    # Editing it means the owner has checked it.
    edited = await client.put(
        f"/api/v1/documents/{body['id']}",
        json={"expires_on": "2027-12-31"},
        headers=auth_headers,
    )

    assert edited.json()["ai_warnings"] == []
    assert edited.json()["ai_filled"] is True


async def test_same_plate_written_differently_is_fine(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        document_reader,
):
    await client.put(
        f"/api/v1/vehicles/{vehicle['id']}",
        json={"registration_number": "AB12 CDE"},
        headers=auth_headers,
    )
    document_reader.result = document_reader.result.model_copy(
        update={"registration_number": "ab12-cde"}
    )

    assert (await scan(client, vehicle, auth_headers)).json()["ai_warnings"] == []


async def test_scan_uses_the_allowance_and_needs_the_owner(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        other_headers: dict,
        document_reader,
        monkeypatch,
):
    stranger = await scan(client, vehicle, other_headers)

    assert stranger.status_code == 404

    monkeypatch.setattr(settings, "free_ai_actions_per_month", 1)

    assert (await scan(client, vehicle, auth_headers)).status_code == 201

    over = await scan(client, vehicle, auth_headers)

    assert over.status_code == 402
    # Refused before calling the AI.
    assert len(document_reader.calls) == 1


async def test_scanning_switched_off_without_an_api_key(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        monkeypatch,
):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    app.dependency_overrides.pop(get_document_reader)

    response = await scan(client, vehicle, auth_headers)

    assert response.status_code == 503

    # Plain uploads still work.
    plain = await client.post(
        f"/api/v1/documents/vehicle/{vehicle['id']}",
        data={"kind": "insurance"},
        files={"file": PHOTO},
        headers=auth_headers,
    )

    assert plain.status_code == 201
    assert plain.json()["ai_filled"] is False
