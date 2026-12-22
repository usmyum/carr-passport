from uuid import UUID, uuid4

from httpx import AsyncClient


async def test_create_make(client: AsyncClient, admin_headers: dict):
    response = await client.post(
        "/api/v1/makes",
        json={"name": "Toyota"},
        headers=admin_headers,
    )

    assert response.status_code == 201

    body = response.json()

    assert body["name"] == "Toyota"
    assert body["slug"] == "toyota"


async def test_duplicate_make_is_rejected(client: AsyncClient, admin_headers: dict):
    await client.post("/api/v1/makes", json={"name": "Toyota"}, headers=admin_headers)

    response = await client.post(
        "/api/v1/makes",
        json={"name": "Toyota"},
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_list_makes(client: AsyncClient, admin_headers: dict):
    await client.post("/api/v1/makes", json={"name": "Honda"}, headers=admin_headers)
    await client.post("/api/v1/makes", json={"name": "Audi"}, headers=admin_headers)

    response = await client.get("/api/v1/makes")

    assert response.status_code == 200

    names = [make["name"] for make in response.json()]

    assert names == ["Audi", "Honda"]


async def test_get_make(client: AsyncClient, make: dict):
    response = await client.get(f"/api/v1/makes/{make['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == make["id"]


async def test_get_missing_make_returns_404(client: AsyncClient):
    response = await client.get(f"/api/v1/makes/{uuid4()}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_update_make(client: AsyncClient, make: dict, admin_headers: dict):
    response = await client.put(
        f"/api/v1/makes/{make['id']}",
        json={"name": "Lexus"},
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Lexus"
    assert response.json()["slug"] == "lexus"


async def test_update_make_to_existing_name_conflicts(
        client: AsyncClient,
        make: dict,
        admin_headers: dict,
):
    await client.post("/api/v1/makes", json={"name": "Honda"}, headers=admin_headers)

    response = await client.put(
        f"/api/v1/makes/{make['id']}",
        json={"name": "Honda"},
        headers=admin_headers,
    )

    assert response.status_code == 409


async def test_delete_make(client: AsyncClient, make: dict, admin_headers: dict):
    response = await client.delete(f"/api/v1/makes/{make['id']}", headers=admin_headers)

    assert response.status_code == 204

    follow_up = await client.get(f"/api/v1/makes/{make['id']}")

    assert follow_up.status_code == 404


async def test_blank_name_is_a_validation_error(client: AsyncClient, admin_headers: dict):
    response = await client.post(
        "/api/v1/makes",
        json={"name": ""},
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_ids_are_uuids(client: AsyncClient, admin_headers: dict):
    """No sequential ids: nothing to count or guess in a URL."""

    response = await client.post("/api/v1/makes", json={"name": "Toyota"}, headers=admin_headers)

    assert UUID(response.json()["id"]).version == 7

    # Anything that isn't a UUID is rejected before it reaches the DB.
    response = await client.get("/api/v1/makes/42")

    assert response.status_code == 422


async def test_catalog_writes_need_an_admin(
        client: AsyncClient,
        make: dict,
        auth_headers: dict,
):
    """Reading is public; changing the catalog everyone shares is not."""

    writes = [
        ("POST", "/api/v1/makes", {"name": "Audi"}),
        ("PUT", f"/api/v1/makes/{make['id']}", {"name": "Lexus"}),
        ("DELETE", f"/api/v1/makes/{make['id']}", None),
        ("POST", f"/api/v1/models/make/{make['id']}", {"name": "Yaris"}),
    ]

    for method, url, body in writes:
        anonymous = await client.request(method, url, json=body)
        assert anonymous.status_code == 401, (method, url)

        signed_in = await client.request(
            method,
            url,
            json=body,
            headers=auth_headers,
        )
        assert signed_in.status_code == 403, (method, url)
        assert signed_in.json()["error"]["code"] == "forbidden"

    still_there = await client.get(f"/api/v1/makes/{make['id']}")

    assert still_there.json()["name"] == "Toyota"
