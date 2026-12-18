import hashlib
from datetime import datetime, timezone

from conftest import auth, register

from app import cloudcopy, health
from app.cloudcopy import RemoteFile

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rf(path, data=b"x", modified="2026-06-01T00:00:00Z", viewed=None, hashed=True, size=None):
    return RemoteFile(path, len(data) if size is None else size, sha(data) if hashed else None, modified, None, viewed)


def test_exact_duplicates_keep_shortest_path_and_count_reclaimable():
    files = [rf("a/report.pdf", b"AAAA"), rf("backup/old/report (1).pdf", b"AAAA"), rf("x/r.pdf", b"AAAA"), rf("other.txt", b"B")]
    d = health.evaluate(files, NOW)["duplicates"]
    assert d["groups"] == 1 and d["extra_copies"] == 2 and d["reclaimable_bytes"] == 8
    assert d["top"][0]["keep"] == "x/r.pdf"


def test_same_name_different_content_is_not_called_duplicate():
    files = [rf("2024/budget.xlsx", b"v1"), rf("2025/budget.xlsx", b"v2"), rf("2025/Budget (1).xlsx", b"v3")]
    r = health.evaluate(files, NOW)
    assert r["duplicates"]["groups"] == 0
    g = r["same_name"]["top"][0]
    assert g["verdict"] == "same name, different content" and len(g["paths"]) == 3


def test_same_name_without_hash_is_marked_unverified():
    files = [rf("a/notes.txt", b"hello", hashed=False), rf("b/notes.txt", b"world", hashed=False)]
    assert health.evaluate(files, NOW)["same_name"]["top"][0]["verdict"] == "same name and size, content not verified"
    r = health.evaluate(files, NOW)
    assert r["duplicates"]["groups"] == 0 and r["scanned"]["no_hash_so_not_compared"] == 2


def test_idle_tiers_and_viewed_time_beats_old_modified_time():
    files = [rf("fresh.txt", b"1", modified="2026-11-01T00:00:00Z"),
             rf("old1.txt", b"22", modified="2025-05-01T00:00:00Z"),          # ~1.6 years
             rf("old2.txt", b"333", modified="2024-05-01T00:00:00Z"),         # ~2.6 years
             rf("old3.txt", b"4444", modified="2020-01-01T00:00:00Z"),        # 6+ years
             rf("opened.txt", b"55555", modified="2020-01-01T00:00:00Z", viewed="2026-12-01T00:00:00Z")]
    idle = health.evaluate(files, NOW, idle_days=365)["idle"]
    assert idle["tiers"]["1-2 years"] == {"files": 1, "bytes": 2}
    assert idle["tiers"]["2-3 years"] == {"files": 1, "bytes": 3}
    assert idle["tiers"]["3+ years"] == {"files": 1, "bytes": 4}
    assert idle["total"]["files"] == 3 and idle["basis_counts"]["viewed"] == 1
    assert "opened.txt" not in [x["path"] for x in idle["top"]]


def test_idle_setting_changes_result_and_missing_dates_are_not_idle():
    files = [rf("a.txt", b"1", modified="2026-01-01T00:00:00Z"), rf("b.txt", b"2", modified=None)]
    assert health.evaluate(files, NOW, idle_days=365)["idle"]["total"]["files"] == 0
    r = health.evaluate(files, NOW, idle_days=90)
    assert r["idle"]["total"]["files"] == 1 and r["idle"]["basis_counts"]["unknown"] == 1


def test_overlap_between_duplicate_and_idle_is_counted_once_and_junk_found():
    old = "2020-01-01T00:00:00Z"
    files = [rf("a.bin", b"ZZ", modified=old), rf("bb/copy.bin", b"ZZ", modified=old), rf("junk.tmp", b"q"), rf("empty", b"")]
    r = health.evaluate(files, NOW)
    assert r["migrate_less"]["bytes_if_skip_duplicates"] == 2
    assert r["migrate_less"]["bytes_if_skip_duplicates_and_idle"] == 4      # 2 duplicate bytes + 2 idle bytes of the keeper
    assert r["junk"]["files"] == 2


class FakeDrive:
    name = "google_drive"
    skipped_native = 3

    def __init__(self, files):
        self.files = files

    async def list_files(self):
        for f in self.files:
            yield f


async def test_endpoint_returns_report_stores_it_audits_and_needs_admin(client):
    cloudcopy.PROVIDERS["google_drive"] = lambda tok: FakeDrive([rf("a/x.pdf", b"AA"), rf("b/x.pdf", b"AA")])
    owner, _ = await register(client, "h@acme.test", "h")
    r = await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "google_drive", "token": "t"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["duplicates"]["extra_copies"] == 1 and body["scanned"]["skipped_google_native"] == 3
    again = await client.get(f"/api/cloud/health-check/{body['id']}", headers=auth(owner))
    assert again.status_code == 200 and again.json()["duplicates"]["groups"] == 1
    stored = await client.database.health_reports.find_one({"_id": body["id"]})
    assert "token" not in str(stored)
    assert "cloud_health_check" in [e["action"] async for e in client.database.audit_events.find({})]
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True
    assert (await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "nope", "token": "t"})).status_code == 501
    assert (await client.post("/api/cloud/health-check", json={"provider": "google_drive", "token": "t"})).status_code in (401, 403)


async def test_admin_can_skip_idle_files_in_the_plan(client):
    old, recent = "2020-01-01T00:00:00Z", "2026-12-01T00:00:00Z"
    files = [rf("old.txt", b"OLD", modified=old), rf("opened.txt", b"OPN", modified=old, viewed=recent),
             rf("new.txt", b"NEW", modified=recent), rf("passport.pdf", b"PP", modified=old)]
    cloudcopy.PROVIDERS["google_drive"] = lambda tok: FakeDrive(files)
    cloudcopy.PROVIDERS["onedrive"] = lambda tok: FakeDrive([])
    owner, _ = await register(client, "idle@acme.test", "idle")
    job = (await client.post("/api/jobs", headers=auth(owner), json={
        "source_type": "cloud", "source_cloud_provider": "google_drive", "target_type": "cloud",
        "cloud_provider": "onedrive", "transport": "cloud", "chunk_size": 1024 * 1024})).json()["id"]
    assert (await client.post(f"/api/jobs/{job}/cloud/scan", headers=auth(owner), json={"source_token": "t"})).status_code == 200
    r = await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner), json={"skip_idle_days": 365})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["idle_skipped"] == 2        # old.txt and passport.pdf (default policy allows both)
    docs = {f["path"]: f async for f in client.database.files.find({"job_id": job})}
    assert docs["old.txt"]["decision"] == "skip" and docs["old.txt"]["rule"] == "Skipped as idle (admin choice)"
    assert docs["opened.txt"]["decision"] == "transfer" and docs["new.txt"]["decision"] == "transfer"
    # Without the option nothing is skipped as idle.
    r = await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))
    assert r.json()["summary"]["idle_skipped"] == 0
