from httpx import AsyncClient


async def test_create_garage(client: AsyncClient, admin_headers: dict):
    response = await client.post(
        "/api/v1/garages",
        json={"name": "Joe's Auto Shop", "phone": "555-1234", "country": "pk"},
        headers=admin_headers,
    )

    assert response.status_code == 201

    body = response.json()

    assert body["name"] == "Joe's Auto Shop"
    assert body["country"] == "PK"
    assert body["slug"] == "joe-s-auto-shop"


async def test_duplicate_garage_is_rejected(client: AsyncClient, admin_headers: dict):
    await client.post("/api/v1/garages", json={"name": "Joe's Auto Shop"}, headers=admin_headers)

    response = await client.post(
        "/api/v1/garages",
        json={"name": "Joe's Auto Shop"},
        headers=admin_headers,
    )

    assert response.status_code == 409


async def test_list_garages(client: AsyncClient, admin_headers: dict):
    await client.post("/api/v1/garages", json={"name": "Zed Motors"}, headers=admin_headers)
    await client.post("/api/v1/garages", json={"name": "Ace Garage"}, headers=admin_headers)

    response = await client.get("/api/v1/garages")

    assert response.status_code == 200

    names = [garage["name"] for garage in response.json()]

    assert names == ["Ace Garage", "Zed Motors"]


async def test_update_garage(client: AsyncClient, admin_headers: dict):
    created = await client.post(
        "/api/v1/garages",
        json={"name": "Old Name"},
        headers=admin_headers,
    )
    garage_id = created.json()["id"]

    response = await client.put(
        f"/api/v1/garages/{garage_id}",
        json={"name": "New Name"},
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json()["name"] == "New Name"


async def test_delete_garage(client: AsyncClient, admin_headers: dict):
    created = await client.post(
        "/api/v1/garages",
        json={"name": "Temporary Garage"},
        headers=admin_headers,
    )
    garage_id = created.json()["id"]

    response = await client.delete(f"/api/v1/garages/{garage_id}", headers=admin_headers)

    assert response.status_code == 204

    follow_up = await client.get(f"/api/v1/garages/{garage_id}")

    assert follow_up.status_code == 404


async def test_unknown_country_is_rejected(client: AsyncClient, admin_headers: dict):
    response = await client.post(
        "/api/v1/garages",
        json={"name": "Nowhere Motors", "country": "XX"},
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "country"


async def test_any_signed_in_user_can_add_a_garage(
        client: AsyncClient,
        auth_headers: dict,
):
    """Owners add the garage they use when they log a service."""

    response = await client.post(
        "/api/v1/garages",
        json={"name": "Corner Garage"},
        headers=auth_headers,
    )

    assert response.status_code == 201

    anonymous = await client.post(
        "/api/v1/garages",
        json={"name": "Spam Garage"},
    )

    assert anonymous.status_code == 401


async def test_only_admins_edit_or_remove_garages(
        client: AsyncClient,
        garage: dict,
        auth_headers: dict,
):
    url = f"/api/v1/garages/{garage['id']}"

    renamed = await client.put(
        url,
        json={"name": "Hijacked"},
        headers=auth_headers,
    )
    deleted = await client.delete(url, headers=auth_headers)

    assert renamed.status_code == 403
    assert deleted.status_code == 403
    assert (await client.get(url)).json()["name"] == "Joe's Auto Shop"
