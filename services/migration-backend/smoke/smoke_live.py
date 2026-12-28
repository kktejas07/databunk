"""Smoke test against a running backend with a real MongoDB. Run inside the backend container:
    docker compose exec -T backend python - first  < smoke/smoke_live.py
    docker compose restart backend
    docker compose exec -T backend python - again  < smoke/smoke_live.py
"first" runs a whole device-to-device move; "again" checks the data is still there after a restart.
"""
import hashlib
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api"
EMAIL, PASSWORD = "smoke@example.test", "correct-horse-battery"


def call(method, path, body=None, token=None, expect=(200, 201), raw=False):
    req = urllib.request.Request(BASE + path, None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, data = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, data = e.code, e.read()
    assert status in expect, f"{method} {path} -> {status} {data[:300]!r}"
    print(f"ok {status} {method} {path}")
    return data if raw else json.loads(data)


def login(password=PASSWORD, expect=(200,), email=EMAIL):
    return call("POST", "/auth/login", {"email": email, "password": password}, expect=expect)


def first():
    token = call("POST", "/auth/register", {"email": EMAIL, "password": PASSWORD, "name": "Smoke", "org_name": "Smoke"})["access_token"]
    old, new = (call("POST", "/devices", {"name": n, "platform": "android", "storage_total": 10**12, "storage_free": 10**11},
                     token)["id"] for n in ("Old phone", "New phone"))
    code = call("POST", "/pairings", {"source_device_id": old}, token)["code"]
    call("POST", "/pairings/claim", {"code": code, "target_device_id": new}, token)
    job = call("POST", "/jobs", {"source_device_id": old, "target_type": "device", "target_device_id": new,
                                 "transport": "wifi_direct"}, token)["id"]
    files = [{"path": f"Documents/file{i}.txt", "size": 1000 + i, "sha256": hashlib.sha256(str(i).encode()).hexdigest()}
             for i in range(25)]
    call("POST", f"/jobs/{job}/manifest", {"files": files, "final": True}, token)
    for step in ("analyze", "approve", "start"):
        call("POST", f"/jobs/{job}/{step}", {} if step != "analyze" else None, token)
    for f in call("GET", f"/jobs/{job}/resume?limit=500", token=token)["files"]:
        call("POST", f"/jobs/{job}/files/{f['file_id']}/chunks", {"index": 0}, token)
        call("POST", f"/jobs/{job}/files/{f['file_id']}/complete", {"target_sha256": f["sha256"]}, token)
    assert call("POST", f"/jobs/{job}/finish", token=token)["status"] == "completed"
    share = call("POST", f"/jobs/{job}/report/share", {"days": 1, "require_pin": False}, token)
    html = call("GET", share["html_url"].removeprefix("/api"), raw=True)
    assert b"<td>Verified on target</td><td>25</td>" in html and b">intact<" in html, "shared report is wrong"
    assert call("GET", "/audit/verify", token=token)["ok"] is True
    for _ in range(8):
        login("wrong-password", expect=(401,), email="nobody@example.test")
    login("wrong-password", expect=(429,), email="nobody@example.test")


def again():
    token = login()["access_token"]
    jobs = call("GET", "/jobs", token=token)
    assert [j["status"] for j in jobs] == ["completed"], jobs
    assert call("GET", "/audit/verify", token=token)["ok"] is True
    login("wrong-password", expect=(429,), email="nobody@example.test")


if __name__ == "__main__":
    {"first": first, "again": again}[sys.argv[1]]()
    print("SMOKE PASSED:", sys.argv[1])
