"""Phase 8: role matrix for every endpoint and every job.

The matrix is read from the routes' FastAPI dependencies, compared with the reviewed copy in
`tests/fixtures/role_matrix.txt` (so a role change is always deliberate), and then enforced over HTTP:
no token → 401, a role below the minimum → 403, for every route.
Regenerate the fixture after a reviewed change with:  python -m tests.test_phase8_rbac > tests/fixtures/role_matrix.txt
"""
import re
from pathlib import Path

import pytest

from tests.conftest import hdr

FIXTURE = Path(__file__).parent / "fixtures" / "role_matrix.txt"
PUBLIC_OK = {  # reachable without a token, by design
    ("WS", "/ws"),  # authenticates with the token subprotocol (tested in test_system_ws_db)
    ("GET", "/api/v1/auth/status"), ("GET", "/api/v1/health"),
    ("GET", "/api/v1/market/upstox/callback"),  # OAuth redirect, accepted only with a state issued to an admin
    ("GET", "/api/v1/market/{broker}/callback"),  # Kite/Fyers login redirect, same state rule
    ("GET", "/zerodha/callback"), ("GET", "/fyers/callback"),  # OpenAlgo-style aliases of the above
    ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/logout"), ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/setup"),  # refused once an administrator exists
    # Phase 10: tredye-noti's order-block view, static page, script and styles only (no data; like the built
    # frontend). Its data comes from /api/v1/orderflow/funnel with the user's token.
    ("GET", "/orderflow-view/"), ("GET", "/orderflow-view/orderblock.css"), ("GET", "/orderflow-view/orderblock-light.css"),
    ("GET", "/orderflow-view/orderblock.js"), ("GET", "/orderflow-view/market-hours.js"),
}


def _roles(dep, acc):
    from app.core import security
    c = dep.call
    if c is security.current_user:
        acc.add("viewer")
    if getattr(c, "__qualname__", "").startswith("require_role"):
        acc.add(c.__closure__[0].cell_contents)
    for d in dep.dependencies:
        _roles(d, acc)
    return acc


def _walk(routes, prefix=""):
    from fastapi.routing import APIRoute, APIWebSocketRoute
    for r in routes:
        if hasattr(r, "original_router"):  # FastAPI's lazily included router
            yield from _walk(r.original_router.routes, prefix + r.include_context.prefix)
        elif isinstance(r, (APIRoute, APIWebSocketRoute)):
            yield prefix + r.path, r


def route_matrix(app) -> list[tuple[str, str, str]]:
    out = set()
    for path, r in _walk(app.router.routes):
        a = _roles(r.dependant, set())
        lvl = "admin" if "admin" in a else "trader" if "trader" in a else "viewer" if a else "public"
        for m in (getattr(r, "methods", None) or ["WS"]):
            if m != "HEAD":
                out.add((lvl, m, path))
    return sorted(out, key=lambda t: (t[2], t[1]))


def job_matrix() -> list[tuple[str, str]]:
    from app.jobs.runner import runner
    return sorted((s["min_role"], s["name"]) for s in runner().specs())


def render(app) -> str:
    lines = ["# endpoints: minimum role, method, path"]
    lines += [f"{lvl:7} {m:6} {p}" for lvl, m, p in route_matrix(app)]
    lines += ["# jobs (POST /jobs): minimum role, name"]
    lines += [f"{lvl:7} {name}" for lvl, name in job_matrix()]
    return "\n".join(lines) + "\n"


def test_role_matrix_matches_reviewed_copy(client, app):
    assert render(app) == FIXTURE.read_text(encoding="utf-8"), (
        "Endpoint or job roles changed. Review the change, then regenerate tests/fixtures/role_matrix.txt "
        "and update docs/SECURITY.md")


def test_only_reviewed_routes_are_public(client, app):
    public = {(m, p) for lvl, m, p in route_matrix(app) if lvl == "public"}
    assert public == PUBLIC_OK


def _fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path).replace("{path:path}", "x")


def _call(client, method, path, headers=None):
    kw = {"headers": headers or {}}
    if method in ("POST", "PUT", "PATCH"):
        kw["json"] = {}
    return client.request(method, _fill(path), **kw)


def test_every_route_enforces_its_role_over_http(client, app, admin, make_user):
    viewer, trader = make_user("vera", "viewer"), make_user("theo", "trader")
    checked = 0
    for lvl, m, p in route_matrix(app):
        if lvl == "public" or m == "WS":
            continue
        r = _call(client, m, p)
        assert r.status_code == 401, (m, p, r.status_code)
        if lvl in ("trader", "admin"):
            r = _call(client, m, p, hdr(viewer))
            assert r.status_code == 403, (m, p, "viewer", r.status_code)
        if lvl == "admin":
            r = _call(client, m, p, hdr(trader))
            assert r.status_code == 403, (m, p, "trader", r.status_code)
        checked += 1
    assert checked > 150


def test_every_job_enforces_its_role(client, admin, make_user):
    viewer, trader = make_user("vince", "viewer"), make_user("tess", "trader")
    for lvl, name in job_matrix():
        if lvl in ("trader", "admin"):
            r = client.post("/api/v1/jobs", headers=hdr(viewer), json={"name": name, "params": {}})
            assert r.status_code == 403, (name, r.status_code)
        if lvl == "admin":
            r = client.post("/api/v1/jobs", headers=hdr(trader), json={"name": name, "params": {}})
            assert r.status_code == 403, (name, r.status_code)


@pytest.mark.parametrize("token", ["", "Bearer", "Bearer not-a-jwt", "Basic YWRtaW46eA=="])
def test_bad_tokens_refused(client, admin, token):
    assert client.get("/api/v1/auth/me", headers={"Authorization": token}).status_code == 401


def test_production_refuses_weak_settings():
    from app.core.config import Settings
    from app.main import check_production_settings
    ok = Settings(env="production", jwt_secret="", secrets_backend="keyring")
    check_production_settings(ok)
    check_production_settings(Settings(env="production", jwt_secret="k" * 32, secrets_backend="file"))
    with pytest.raises(RuntimeError, match="32 characters"):
        check_production_settings(Settings(env="production", jwt_secret="short-secret", secrets_backend="keyring"))
    with pytest.raises(RuntimeError, match="tests only"):
        check_production_settings(Settings(env="production", jwt_secret="", secrets_backend="memory"))
    check_production_settings(Settings(env="development", jwt_secret="short", secrets_backend="memory"))


if __name__ == "__main__":  # regenerate the fixture (see module docstring)
    import os
    import sys
    import tempfile
    os.environ.update({"UTP_DATA_DIR": tempfile.mkdtemp(prefix="utp-matrix-"), "UTP_DATABASE_URL": "sqlite://",
                       "UTP_SECRETS_BACKEND": "memory", "UTP_JWT_SECRET": "matrix-only-" + "x" * 40,
                       "UTP_SCHEDULER_ENABLED": "false", "UTP_FRONTEND_DIST": "does-not-exist", "UTP_ENV": "test",
                       "UTP_LOG_LEVEL": "ERROR", "UTP_MARKET_DEFAULT_PROVIDER": "demo"})
    from app.main import create_app
    sys.stdout.write(render(create_app()))
