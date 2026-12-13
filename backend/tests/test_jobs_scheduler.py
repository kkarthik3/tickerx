import threading
import time

from tests.conftest import hdr


def _wait(client, headers, jid, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/v1/jobs/{jid}", headers=headers).json()
        if j["state"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_job_dedupe_progress_and_result(client, admin):
    from app.jobs.runner import runner
    gate = threading.Event()
    calls = []

    def slow(n: int, job):
        calls.append(n)
        job.progress(1, 2, "half")
        gate.wait(2)
        return {"n": n * 2}

    runner().register("test.slow", slow, "Slow test", label_param="n")
    h = hdr(admin)
    a = client.post("/api/v1/jobs", headers=h, json={"name": "test.slow", "params": {"n": 3}}).json()
    b = client.post("/api/v1/jobs", headers=h, json={"name": "test.slow", "params": {"n": 3}}).json()
    assert a["id"] == b["id"] and a["label"] == "Slow test · 3"
    gate.set()
    done = _wait(client, h, a["id"])
    assert done["state"] == "done" and done["result"] == {"n": 6}
    assert done["progress"]["what"] == "half"
    # finished < 20 s ago: reused
    c = client.post("/api/v1/jobs", headers=h, json={"name": "test.slow", "params": {"n": 3}}).json()
    assert c["id"] == a["id"] and calls == [3]


def test_job_error_recorded(client, admin):
    from app.db.base import session_scope
    from app.db.models import JobRecord
    from app.jobs.runner import runner

    def boom():
        raise ValueError("nope")

    runner().register("test.boom", boom, "Boom")
    j = client.post("/api/v1/jobs", headers=hdr(admin), json={"name": "test.boom"}).json()
    done = _wait(client, hdr(admin), j["id"])
    assert done["state"] == "error" and "nope" in done["error"]
    time.sleep(0.1)
    with session_scope() as db:
        rec = db.get(JobRecord, j["id"])
        assert rec.state == "error"


def test_job_role_and_unknown(client, admin, make_user):
    viewer = make_user("val", "viewer")
    r = client.post("/api/v1/jobs", headers=hdr(viewer), json={"name": "maintenance.prune"})
    assert r.status_code == 403
    assert client.post("/api/v1/jobs", headers=hdr(admin), json={"name": "nope"}).status_code == 404
    assert client.get("/api/v1/jobs/doesnotexist", headers=hdr(admin)).json()["error"]["code"] == "job_expired"


def test_scheduler_describe_update_run(client, admin, make_user):
    h = hdr(admin)
    tasks = {t["name"]: t for t in client.get("/api/v1/scheduler", headers=h).json()}
    assert tasks["maintenance.prune"]["last_status"] == "never"
    r = client.patch("/api/v1/scheduler/maintenance.prune", headers=h, json={"interval_seconds": 120, "enabled": False})
    t = {x["name"]: x for x in r.json()}["maintenance.prune"]
    assert t["interval_seconds"] == 120 and t["enabled"] is False
    assert client.post("/api/v1/scheduler/maintenance.prune/run", headers=h).json()["status"] == "ok"
    t = {x["name"]: x for x in client.get("/api/v1/scheduler", headers=h).json()}["maintenance.prune"]
    assert t["last_status"] == "ok" and t["run_count"] == 1
    trader = make_user("ted", "trader")
    assert client.post("/api/v1/scheduler/maintenance.prune/run", headers=hdr(trader)).status_code == 403


def test_prune_removes_revoked_tokens(client, admin):
    client.post("/api/v1/auth/logout", json={"refresh_token": admin["_refresh"]})
    from app.jobs.maintenance import prune
    assert prune()["refresh_tokens_removed"] >= 1
