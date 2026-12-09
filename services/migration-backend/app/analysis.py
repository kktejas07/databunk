"""Pre-migration analysis over the manifest. Works on metadata only."""
import re
from collections import defaultdict
from datetime import datetime, timedelta

JUNK_PARTS = ("/cache/", "/.cache/", "/.thumbnails/", "/tmp/", "/temp/", "/.trash/")
JUNK_EXT = ("tmp", "crdownload", "part", "thumb")
# File-name hints only. Content scanning for ID or card numbers happens on the
# device, which sends its result as `device_label`.
RESTRICTED_HINTS = (
    "passport", "aadhaar", "aadhar", "pan_card", "pancard", "ssn", "driving_licen",
    "bank_statement", "credit_card", "debit_card", "medical", "prescription",
)
CONFIDENTIAL_HINTS = (
    "contract", "payroll", "salary", "payslip", "invoice", "nda", "offer_letter",
    "tax", "confidential",
)
LEVELS = ("public", "internal", "confidential", "restricted")


def extension(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def classify(path: str, device_label: str | None) -> str:
    name = re.sub(r"[\s\-]+", "_", path.rsplit("/", 1)[-1].lower())
    by_name = "internal"
    if any(h in name for h in RESTRICTED_HINTS):
        by_name = "restricted"
    elif any(h in name for h in CONFIDENTIAL_HINTS):
        by_name = "confidential"
    if device_label in LEVELS:
        # Take the stricter of the two, so a name can never downgrade a content scan.
        return max(by_name, device_label, key=LEVELS.index)
    return by_name


def is_junk(path: str, size: int) -> bool:
    lowered = "/" + path.lower().lstrip("/")
    return size == 0 or extension(path) in JUNK_EXT or any(p in lowered for p in JUNK_PARTS)


def analyze(files: list[dict], now: datetime, stale_days: int, large_bytes: int) -> None:
    """Add `classification` and `flags` to each file dict in place."""
    cutoff = now - timedelta(days=stale_days)
    by_hash: dict[str, list[dict]] = defaultdict(list)
    by_phash: dict[str, list[dict]] = defaultdict(list)

    for f in files:
        modified = f.get("modified_at")
        if isinstance(modified, str):
            modified = datetime.fromisoformat(modified)
        f["classification"] = classify(f["path"], f.get("device_label"))
        f["flags"] = {
            "junk": is_junk(f["path"], f["size"]),
            "stale": bool(modified and modified < cutoff),
            "large": f["size"] >= large_bytes,
            "duplicate_of": None,
            "near_duplicate": False,
        }
        if f["size"] > 0:
            by_hash[f["sha256"]].append(f)

    # Exact duplicates: keep the copy with the shortest path, flag the rest.
    for group in by_hash.values():
        if len(group) > 1:
            group.sort(key=lambda f: (len(f["path"]), f["path"]))
            for dup in group[1:]:
                dup["flags"]["duplicate_of"] = group[0]["path"]

    # Near duplicates (same perceptual hash, different bytes) are flagged for
    # review only; they are never skipped automatically.
    for f in files:
        if f.get("phash") and not f["flags"]["duplicate_of"]:
            by_phash[f["phash"]].append(f)
    for group in by_phash.values():
        if len(group) > 1:
            for f in group:
                f["flags"]["near_duplicate"] = True
