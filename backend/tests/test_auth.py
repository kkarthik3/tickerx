from tests.conftest import ADMIN_PW, hdr


def test_setup_flow_once(client):
    assert client.get("/api/v1/auth/status").json() == {"setup_required": True}
    r = client.post("/api/v1/auth/setup", json={"username": "admin", "password": ADMIN_PW})
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["role"] == "admin" and body["access_token"] and body["refresh_token"]
    assert client.get("/api/v1/auth/status").json() == {"setup_required": False}
    again = client.post("/api/v1/auth/setup", json={"username": "xavier", "password": ADMIN_PW})
    assert again.status_code == 409 and again.json()["error"]["code"] == "setup_done"


def test_weak_password_rejected(client):
    r = client.post("/api/v1/auth/setup", json={"username": "admin", "password": "short"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "weak_password"


def test_login_and_me(client, admin):
    r = client.post("/api/v1/auth/login", json={"username": "ADMIN", "password": ADMIN_PW})
    assert r.status_code == 200
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["username"] == "admin"


def test_bad_login_and_throttle(client, admin):
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": ADMIN_PW})
    assert r.status_code == 429


def test_requires_token(client, admin):
    assert client.get("/api/v1/auth/me").status_code == 401
    r = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_refresh_rotation_and_logout(client, admin):
    old = admin["_refresh"]
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": old})
    assert r.status_code == 200
    new = r.json()["refresh_token"]
    assert new != old
    # rotated token cannot be replayed
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": old}).status_code == 401
    client.post("/api/v1/auth/logout", json={"refresh_token": new})
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": new}).status_code == 401


def test_change_password(client, admin):
    r = client.put("/api/v1/auth/me/password", headers=hdr(admin),
                   json={"current_password": ADMIN_PW, "new_password": "brand-new-password-1"})
    assert r.status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": ADMIN_PW}).status_code == 401
    assert client.post("/api/v1/auth/login",
                       json={"username": "admin", "password": "brand-new-password-1"}).status_code == 200


def test_preferences_merge(client, admin):
    client.put("/api/v1/auth/me/preferences", headers=hdr(admin), json={"theme": "dark"})
    r = client.put("/api/v1/auth/me/preferences", headers=hdr(admin), json={"lang": "hinglish"})
    assert r.json()["preferences"] == {"theme": "dark", "lang": "hinglish"}


def test_error_envelope_has_request_id(client):
    r = client.get("/api/v1/auth/me", headers={"x-request-id": "abc123"})
    assert r.json()["error"]["request_id"] == "abc123"
    assert r.headers["x-request-id"] == "abc123"
