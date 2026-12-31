import hashlib
from datetime import datetime, timezone

from conftest import auth, register

from app import cloudcopy, health, report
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


def test_files_unused_for_less_than_a_year_are_not_called_1_to_2_years_old():
    files = [rf("spring.txt", b"1", modified="2026-06-01T00:00:00Z"), rf("old.txt", b"22", modified="2025-05-01T00:00:00Z")]
    idle = health.evaluate(files, NOW, idle_days=90)["idle"]
    assert idle["tiers"]["Under 1 year"] == {"files": 1, "bytes": 1} and idle["tiers"]["1-2 years"] == {"files": 1, "bytes": 2}
    assert "Under 1 year" not in health.evaluate(files, NOW, idle_days=365)["idle"]["tiers"]


def test_why_left_names_the_rule_and_the_other_copy():
    f = {"decision": "skip", "rule": "Skip exact duplicates", "flags": {"duplicate_of": "a/x.pdf", "junk": False}}
    assert report.why_left(f) == "Skip exact duplicates, same content as a/x.pdf"
    assert report.why_left({"decision": "block", "rule": "No videos"}) == "Blocked by policy: No videos"
    assert "exists only in the source" in report.why_left({"decision": "skip", "rule": "Skipped as idle (admin choice)"})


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
    assert docs["old.txt"]["decision"] == "skip" and docs["old.txt"]["rule"] == report.IDLE_RULE
    assert docs["opened.txt"]["decision"] == "transfer" and docs["new.txt"]["decision"] == "transfer"
    left = (await client.get(f"/api/jobs/{job}/left-behind", headers=auth(owner))).json()
    assert left["total"] == 2 and [f["path"] for f in left["files"]] == ["old.txt", "passport.pdf"]
    assert all("exists only in the source" in f["reason"] for f in left["files"])
    second = (await client.get(f"/api/jobs/{job}/left-behind?skip=1&limit=1", headers=auth(owner))).json()
    assert second["total"] == 2 and [f["path"] for f in second["files"]] == ["passport.pdf"]
    stranger, _ = await register(client, "other@else.test", "other")
    assert (await client.get(f"/api/jobs/{job}/left-behind", headers=auth(stranger))).status_code == 404
    r = await report.build(client.database, await client.database.jobs.find_one({"_id": job}))
    assert [f["path"] for f in r["left_behind"]] == ["old.txt", "passport.pdf"] and r["unused_not_copied"]["files"] == 2
    assert any("2 files" in x and "exist only in the source" in x for x in r["recommendations"])
    assert "passport.pdf" in report.render_html(r)
    # Without the option nothing is skipped as idle.
    r = await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))
    assert r.json()["summary"]["idle_skipped"] == 0


def test_types_breakdown_and_layout_paths_never_clash():
    from app import organize
    rows = organize.breakdown([("a/x.PDF", 10), ("b/y.pdf", 5), ("p/img.jpg", 100), ("n/noext", 1), (".hidden", 1)])
    assert rows[0]["category"] == "Photos" and {r["category"] for r in rows} == {"Photos", "Documents", "Other"}
    docs = next(r for r in rows if r["category"] == "Documents")
    assert docs["files"] == 2 and docs["top_extensions"][0] == {"ext": "pdf", "files": 2, "bytes": 15}
    items = [{"path": "a/report.pdf", "modified_at": "2024-03-01T00:00:00Z"},
             {"path": "b/Report.pdf", "modified_at": "2024-09-01T00:00:00Z"},
             {"path": "c/report.pdf", "modified_at": None}]
    flat = organize.plan_paths(items, "by_type")
    assert len({v.lower() for v in flat.values()}) == 3 and all(v.startswith("Documents/") for v in flat.values())
    yr = organize.plan_paths(items, "by_type_year")
    assert yr["a/report.pdf"] == "Documents/2024/report.pdf" and yr["c/report.pdf"] == "Documents/Undated/report.pdf"
    assert organize.plan_paths(items, "keep")["b/Report.pdf"] == "b/Report.pdf"


async def test_layout_preview_saves_nothing_then_copy_lands_in_new_folders(client):
    from test_cloud import FakeCloud, relay
    src, dst = FakeCloud("google_drive", {"docs/a.txt": b"hello" * 100, "pics/b.jpg": b"J" * 50, "other/b.jpg": b"K" * 60}), FakeCloud("onedrive")
    cloudcopy.PROVIDERS["google_drive"] = lambda tok: src
    cloudcopy.PROVIDERS["onedrive"] = lambda tok: dst
    owner, _ = await register(client, "lay@acme.test", "lay")
    job = (await client.post("/api/jobs", headers=auth(owner), json={
        "source_type": "cloud", "source_cloud_provider": "google_drive", "target_type": "cloud",
        "cloud_provider": "onedrive", "transport": "cloud", "chunk_size": 1024 * 1024})).json()["id"]
    await client.post(f"/api/jobs/{job}/cloud/scan", headers=auth(owner), json={"source_token": "t"})
    assert (await client.post(f"/api/jobs/{job}/organize", headers=auth(owner), json={"layout": "by_type"})).status_code == 409  # not analyzed yet
    await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))
    r = await client.post(f"/api/jobs/{job}/organize", headers=auth(owner), json={"layout": "by_type"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is False and {f["folder"] for f in body["folders"]} == {"Documents", "Photos"}
    assert body["renamed_to_avoid_clash"] == 1                       # the second b.jpg becomes "b (2).jpg"
    assert not [f async for f in client.database.files.find({"job_id": job}) if "target_path" in f]
    r = await client.post(f"/api/jobs/{job}/organize", headers=auth(owner), json={"layout": "by_type", "preview": False})
    assert r.json()["saved"] is True
    assert (await client.post(f"/api/jobs/{job}/approve", headers=auth(owner), json={})).status_code == 200
    assert (await client.post(f"/api/jobs/{job}/start", headers=auth(owner))).status_code == 200
    out = (await relay(client, owner, job)).json()
    assert out["verified"] == 3 and out["failed"] == 0
    assert sorted(dst.files) == ["Documents/a.txt", "Photos/b (2).jpg", "Photos/b.jpg"]
    assert (await client.post(f"/api/jobs/{job}/organize", headers=auth(owner), json={"layout": "keep"})).status_code == 409  # locked after approval
    assert "layout_chosen" in [e["action"] async for e in client.database.audit_events.find({})]
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True
