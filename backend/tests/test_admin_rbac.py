from tests.conftest import hdr


def test_roles_enforced(client, admin, make_user):
    viewer = make_user("vic", "viewer")
    trader = make_user("tina", "trader")
    for h in (viewer, trader):
        assert client.get("/api/v1/users", headers=hdr(h)).status_code == 403
        assert client.get("/api/v1/audit", headers=hdr(h)).status_code == 403
        assert client.get("/api/v1/auth/me", headers=hdr(h)).status_code == 200
    assert client.get("/api/v1/users", headers=hdr(admin)).status_code == 200


def test_user_crud_and_audit(client, admin, make_user):
    u = make_user("sam", "viewer")
    r = client.patch(f"/api/v1/users/{u['_id']}", headers=hdr(admin), json={"role": "trader"})
    assert r.json()["role"] == "trader"
    r = client.patch(f"/api/v1/users/{u['_id']}", headers=hdr(admin), json={"is_active": False})
    assert r.json()["is_active"] is False
    # disabled user's token stops working
    assert client.get("/api/v1/auth/me", headers=hdr(u)).status_code == 401
    assert client.delete(f"/api/v1/users/{u['_id']}", headers=hdr(admin)).json() == {"ok": True}
    actions = [a["action"] for a in client.get("/api/v1/audit", headers=hdr(admin)).json()]
    assert {"user.create", "user.update", "user.delete", "auth.setup"} <= set(actions)


def test_duplicate_and_invalid_role(client, admin, make_user):
    make_user("dup", "viewer")
    r = client.post("/api/v1/users", headers=hdr(admin),
                    json={"username": "DUP", "password": "user-password-123"})
    assert r.status_code == 409
    r = client.post("/api/v1/users", headers=hdr(admin),
                    json={"username": "xavier", "password": "user-password-123", "role": "god"})
    assert r.status_code == 400


def test_last_admin_protected(client, admin):
    me = client.get("/api/v1/auth/me", headers=hdr(admin)).json()
    r = client.patch(f"/api/v1/users/{me['id']}", headers=hdr(admin), json={"role": "viewer"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_admin"
    assert client.delete(f"/api/v1/users/{me['id']}", headers=hdr(admin)).status_code == 409


def test_secrets_write_only(client, admin, make_user):
    r = client.put("/api/v1/secrets/angel_api_key", headers=hdr(admin), json={"value": "s3cr3t", "provider": "angel"})
    assert r.status_code == 200
    listing = client.get("/api/v1/secrets", headers=hdr(admin)).json()
    assert listing[0]["name"] == "angel_api_key" and "value" not in listing[0]
    assert "s3cr3t" not in client.get("/api/v1/secrets", headers=hdr(admin)).text
    from app.core.secrets import get_secret
    assert get_secret("angel_api_key") == "s3cr3t"
    assert client.put("/api/v1/secrets/jwt_secret", headers=hdr(admin), json={"value": "x"}).status_code == 400
    assert client.put("/api/v1/secrets/Bad-Name", headers=hdr(admin), json={"value": "x"}).status_code == 400
    trader = make_user("tom", "trader")
    assert client.get("/api/v1/secrets", headers=hdr(trader)).status_code == 403
    client.delete("/api/v1/secrets/angel_api_key", headers=hdr(admin))
    assert get_secret("angel_api_key") is None
    assert client.get("/api/v1/secrets", headers=hdr(admin)).json() == []


def test_global_settings(client, admin):
    r = client.put("/api/v1/settings/risk", headers=hdr(admin), json={"max_daily_loss": 3000, "budget": 500000})
    assert r.json() == {"max_daily_loss": 3000, "budget": 500000}
    assert client.get("/api/v1/settings/risk", headers=hdr(admin)).json()["budget"] == 500000
