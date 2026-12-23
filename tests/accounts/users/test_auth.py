from datetime import UTC, timedelta
from uuid import uuid4

import bcrypt
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utc_now
from app.modules.accounts.users.jobs import purge_expired_tokens
from app.modules.accounts.users.models import RefreshToken
from app.modules.accounts.users.repository import RefreshTokenRepository
from app.shared.security import create_access_token, hash_password, verify_password


async def test_register(client: AsyncClient):
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "new@example.com", "password": "supersecret"},
    )

    assert response.status_code == 201

    body = response.json()

    assert "access_token" in body
    assert "refresh_token" in body


async def test_duplicate_email_conflicts(client: AsyncClient, user: dict):
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "supersecret"},
    )

    assert response.status_code == 409


async def test_login(client: AsyncClient, user: dict):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "supersecret"},
    )

    assert response.status_code == 200
    assert "access_token" in response.json()


async def test_login_with_wrong_password_returns_401(
        client: AsyncClient,
        user: dict,
):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "wrong-password"},
    )

    assert response.status_code == 401


async def test_refresh_returns_new_access_token(
        client: AsyncClient,
        user: dict,
):
    response = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": user["refresh_token"]},
    )

    assert response.status_code == 200
    assert "access_token" in response.json()


async def test_get_me(client: AsyncClient, user: dict, auth_headers: dict):
    response = await client.get(
        "/api/v1/users/me",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["email"] == "owner@example.com"


async def test_get_me_without_token_returns_401(client: AsyncClient):
    response = await client.get("/api/v1/users/me")

    assert response.status_code == 401


async def test_get_me_with_garbage_token_returns_401(client: AsyncClient):
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": "Bearer not-a-real-token"},
    )

    assert response.status_code == 401


async def test_get_me_with_expired_token_returns_401(
        client: AsyncClient,
        user: dict,
):
    from datetime import datetime, timedelta

    import jwt

    from app.core.config import settings

    expired_token = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "iat": datetime.now(UTC) - timedelta(hours=1),
            "exp": datetime.now(UTC) - timedelta(minutes=1),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )

    assert response.status_code == 401


async def test_get_me_with_refresh_token_returns_401(
        client: AsyncClient,
        user: dict,
):
    """A refresh token must not work as an access token."""

    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {user['refresh_token']}"},
    )

    assert response.status_code == 401


async def test_token_from_before_uuid_ids_is_rejected(client: AsyncClient):
    """Access tokens issued when user ids were integers carry `sub: "5"`:
    a clean 401, so the app just asks the user to log in again."""

    token = create_access_token(5)

    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


async def test_purge_expired_tokens(
        client: AsyncClient,
        db: AsyncSession,
        user: dict,
):
    """The nightly job removes expired tokens and leaves live ones."""

    repository = RefreshTokenRepository(db)
    live = await repository.list()
    expired = RefreshToken(
        id=str(uuid4()),
        user_id=live[0].user_id,
        family_id=str(uuid4()),
        expires_at=utc_now() - timedelta(days=1),
    )
    await repository.create(expired)

    await purge_expired_tokens(db)

    assert {token.id for token in await repository.list()} == {
        token.id for token in live
    }

    # The account still works: its live refresh token was kept.
    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": user["refresh_token"]},
    )

    assert refreshed.status_code == 200


async def test_unknown_email_costs_a_full_password_check(
        client: AsyncClient,
        user: dict,
        monkeypatch,
):
    """Otherwise a fast "no" would reveal which emails have accounts."""

    checks = []
    real_checkpw = bcrypt.checkpw
    monkeypatch.setattr(
        bcrypt,
        "checkpw",
        lambda password, hashed: checks.append(1) or real_checkpw(password, hashed),
    )

    for email in ("owner@example.com", "nobody@example.com"):
        response = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "wrong-password"},
        )
        assert response.status_code == 401

    assert len(checks) == 2


async def test_password_hashing():
    hashed = await hash_password("supersecret")

    assert await verify_password("supersecret", hashed)
    assert not await verify_password("wrong", hashed)
    assert not await verify_password("supersecret", None)
    assert not await verify_password("supersecret", "not-a-bcrypt-hash")
