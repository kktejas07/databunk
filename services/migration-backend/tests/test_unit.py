from datetime import datetime, timedelta, timezone

from app import analysis, audit, policy
from app.security import hash_password, verify_password


def test_password_hash_roundtrip():
    stored = hash_password("correct-horse-battery")
    assert stored.startswith("scrypt$")
    assert verify_password("correct-horse-battery", stored)
    assert not verify_password("wrong-password-here", stored)
    assert not verify_password("anything", "garbage")


def test_classification_takes_stricter_of_name_and_device_scan():
    assert analysis.classify("/DCIM/IMG_1.jpg", None) == "internal"
    assert analysis.classify("/Docs/Passport Scan.pdf", None) == "restricted"
    assert analysis.classify("/Docs/payroll-march.xlsx", None) == "confidential"
    # A content scan on the device can raise the level but a name can never lower it.
    assert analysis.classify("/Docs/notes.txt", "restricted") == "restricted"
    assert analysis.classify("/Docs/passport.pdf", "public") == "restricted"


def test_junk_detection():
    assert analysis.is_junk("/a/b/file.tmp", 10)
    assert analysis.is_junk("/Android/data/app/cache/x.bin", 10)
    assert analysis.is_junk("/a/empty.txt", 0)
    assert not analysis.is_junk("/DCIM/IMG_1.jpg", 10)


def test_duplicate_stale_large_and_near_duplicate():
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    old = (now - timedelta(days=900)).isoformat()
    files = [
        {"path": "/a/photo.jpg", "size": 5, "sha256": "h1", "modified_at": now.isoformat()},
        {"path": "/backup/copy of photo.jpg", "size": 5, "sha256": "h1", "modified_at": now.isoformat()},
        {"path": "/old/report.pdf", "size": 2 * 1024**3, "sha256": "h2", "modified_at": old},
        {"path": "/b/p1.jpg", "size": 7, "sha256": "h3", "phash": "abc", "modified_at": now.isoformat()},
        {"path": "/b/p2.jpg", "size": 8, "sha256": "h4", "phash": "abc", "modified_at": now.isoformat()},
    ]
    analysis.analyze(files, now, stale_days=730, large_bytes=1024**3)
    kept, dup = files[0], files[1]
    assert kept["flags"]["duplicate_of"] is None
    assert dup["flags"]["duplicate_of"] == "/a/photo.jpg"      # shortest path is kept
    assert files[2]["flags"]["stale"] and files[2]["flags"]["large"]
    assert files[3]["flags"]["near_duplicate"] and files[4]["flags"]["near_duplicate"]
    assert not files[3]["flags"]["duplicate_of"]               # near duplicates are never auto-skipped


def test_zero_byte_files_are_not_duplicates_of_each_other():
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    files = [{"path": f"/e{i}", "size": 0, "sha256": "same"} for i in range(2)]
    analysis.analyze(files, now, 730, 1024**3)
    assert all(f["flags"]["duplicate_of"] is None for f in files)


def test_policy_first_match_wins_and_default_allows():
    rules = [
        {"name": "Allow PDFs", "priority": 5, "action": "allow", "conditions": {"extensions": ["pdf"]}},
        {"name": "Block restricted", "priority": 10, "action": "block", "conditions": {"classification": ["restricted"]}},
    ]
    base = {"ext": "pdf", "size": 1, "path": "/x.pdf", "classification": "restricted", "is_duplicate": False,
            "is_junk": False, "transport": "usb", "target_type": "device"}
    assert policy.evaluate(rules, base) == ("allow", "Allow PDFs")       # lower priority number runs first
    assert policy.evaluate(rules, {**base, "ext": "doc"}) == ("block", "Block restricted")
    assert policy.evaluate(rules, {**base, "ext": "doc", "classification": "internal"}) == ("allow", "Default: allow")


def test_template_blocks_restricted_to_cloud_only():
    rules = policy.TEMPLATES["regulated_data"]
    facts = {"ext": "pdf", "size": 1, "path": "/passport.pdf", "classification": "restricted",
             "is_duplicate": False, "is_junk": False, "transport": "cloud", "target_type": "cloud"}
    assert policy.evaluate(rules, facts)[0] == "block"
    assert policy.evaluate(rules, {**facts, "target_type": "device"})[0] == "require_approval"


async def test_audit_chain_detects_edit_and_deletion():
    from mongomock_motor import AsyncMongoMockClient

    db = AsyncMongoMockClient()["unit"]
    for i in range(4):
        await audit.record(db, "org", "u", f"action{i}")
    assert (await audit.verify(db, "org"))["ok"]

    await db.audit_events.update_one({"seq": 2}, {"$set": {"actor": "someone-else"}})
    broken = await audit.verify(db, "org")
    assert not broken["ok"] and broken["broken_at_seq"] == 2

    await db.audit_events.update_one({"seq": 2}, {"$set": {"actor": "u"}})
    assert (await audit.verify(db, "org"))["ok"]
    await db.audit_events.delete_one({"seq": 3})
    assert not (await audit.verify(db, "org"))["ok"]
