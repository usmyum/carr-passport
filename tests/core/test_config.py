"""Settings refuse to start a non-local deployment with a weak secret."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = {"database_url": "postgresql+psycopg://x@y/z"}


@pytest.mark.parametrize("secret", ["change-me-in-production", "short-secret"])
def test_weak_jwt_secret_is_refused_outside_local(secret):
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(**BASE, app_env="production", jwt_secret_key=secret)


def test_weak_secret_is_fine_locally_and_strong_one_anywhere():
    Settings(**BASE, app_env="local", jwt_secret_key="change-me-in-production")
    Settings(**BASE, app_env="production", jwt_secret_key="x" * 64)
