import os
import tempfile

os.environ.update({
    "UTP_DATA_DIR": tempfile.mkdtemp(prefix="utp-test-"),
    "UTP_MARKET_DEFAULT_PROVIDER": "demo",
    "UTP_NSE_HOLIDAYS_ON_START": "false",
    "UTP_PYNE_CATALOG_ON_START": "false",
    "UTP_ENV": "test",
    "UTP_DATABASE_URL": "sqlite://",
    "UTP_SECRETS_BACKEND": "memory",
    "UTP_JWT_SECRET": "test-secret-not-for-production-0123456789",
    "UTP_SCHEDULER_ENABLED": "false",
    "UTP_LOG_JSON": "false",
    "UTP_LOG_LEVEL": "WARNING",
    "UTP_FRONTEND_DIST": "does-not-exist",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ADMIN_PW = "admin-password-123"


@pytest.fixture
def app():
    from app.api.v1 import auth
    from app.core import secrets, security
    from app.core.config import get_settings
    get_settings.cache_clear()
    secrets.reset_backend()
    security.reset_jwt_cache()
    auth._FAILS.clear()
    from app.market_data import bars
    from app.market_data.registry import REGISTRY
    bars.reset_store()
    REGISTRY.clear()
    from app.main import create_app
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin(client):
    r = client.post("/api/v1/auth/setup", json={"username": "admin", "password": ADMIN_PW})
    assert r.status_code == 200, r.text
    tok = r.json()
    return {"Authorization": f"Bearer {tok['access_token']}", "_refresh": tok["refresh_token"]}


def hdr(h: dict) -> dict:
    return {k: v for k, v in h.items() if not k.startswith("_")}


@pytest.fixture
def make_user(client, admin):
    def _make(username: str, role: str) -> dict:
        r = client.post("/api/v1/users", headers=hdr(admin),
                        json={"username": username, "password": "user-password-123", "role": role})
        assert r.status_code == 201, r.text
        t = client.post("/api/v1/auth/login", json={"username": username, "password": "user-password-123"}).json()
        return {"Authorization": f"Bearer {t['access_token']}", "_id": r.json()["id"]}
    return _make
