"""Drive health check: what is worth moving? Works on file metadata only; nothing is downloaded, changed or deleted.

Finds (1) exact duplicates (same SHA-256), (2) same-name files in different places, (3) idle files by age, and (4) junk.
Every result is a recommendation. Idle never means "safe to delete": the report only helps the owner decide.
"""
import re
from collections import defaultdict
from datetime import datetime, timezone

from . import organize
from .cloudcopy import RemoteFile

# Idle tiers in days. A file lands in the highest tier it reaches; below `idle_days` it is "active".
TIERS = (("Under 1 year", 0), ("1-2 years", 365), ("2-3 years", 730), ("3+ years", 1095))
JUNK_EXT = {"tmp", "crdownload", "part", "thumb", "ds_store"}
COPY_NOISE = re.compile(r"(\s*\(\d+\)|\s*-\s*copy(\s*\(\d+\))?|\s+copy(\s+\d+)?|^copy of\s+)", re.I)
MAX_GROUPS = 50
MAX_IDLE_FILES = 100


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _base(path: str) -> tuple[str, str]:
    name = path.rsplit("/", 1)[-1]
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    return COPY_NOISE.sub("", stem.strip().lower()).strip(), ext.lower()


def _top(path: str) -> str:
    return path.split("/", 1)[0] if "/" in path else "(top level)"


def evaluate(files: list[RemoteFile], now: datetime, idle_days: int = 365, skipped_native: int = 0) -> dict:
    total_bytes = sum(f.size for f in files)

    # 1. Exact duplicates: same SHA-256, same size. The copy with the shortest path is the suggested keeper.
    by_hash: dict[str, list[RemoteFile]] = defaultdict(list)
    no_hash = 0
    for f in files:
        if f.size == 0:
            continue
        if f.sha256:
            by_hash[f.sha256].append(f)
        else:
            no_hash += 1
    dup_groups, dup_paths = [], set()
    for sha, group in by_hash.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda f: (len(f.path), f.path))
        extra = group[1:]
        dup_paths.update(f.path for f in extra)
        dup_groups.append({"keep": group[0].path, "copies": [f.path for f in extra], "size_each": group[0].size,
                           "reclaimable_bytes": sum(f.size for f in extra)})
    dup_groups.sort(key=lambda g: -g["reclaimable_bytes"])

    # 2. Same name in different places that is NOT an exact duplicate: probably versions or look-alikes.
    by_name: dict[tuple[str, str], list[RemoteFile]] = defaultdict(list)
    for f in files:
        if f.path not in dup_paths and f.size > 0:
            by_name[_base(f.path)].append(f)
    name_groups = []
    for (stem, ext), group in by_name.items():
        if len(group) < 2 or not stem:
            continue
        hashes = {f.sha256 for f in group if f.sha256}
        if len(hashes) == len(group):
            verdict = "same name, different content"
        elif not hashes and len({f.size for f in group}) == 1:
            verdict = "same name and size, content not verified"
        else:
            verdict = "same name, content not compared"
        name_groups.append({"name": f"{stem}.{ext}" if ext else stem, "verdict": verdict,
                            "paths": sorted(f.path for f in group), "total_bytes": sum(f.size for f in group)})
    name_groups.sort(key=lambda g: -g["total_bytes"])

    # 3. Idle files by age. "Last used" is the later of last-viewed (when the provider reports it) and last-modified.
    tiers = TIERS if idle_days < 365 else TIERS[1:]
    idle = {name: {"files": 0, "bytes": 0} for name, _ in tiers}
    idle_files, by_folder = [], defaultdict(lambda: {"files": 0, "bytes": 0, "idle_bytes": 0})
    basis = {"viewed": 0, "modified": 0, "unknown": 0}
    idle_total = {"files": 0, "bytes": 0}
    idle_unique_bytes = 0      # idle bytes that are not already counted as duplicate copies
    for f in files:
        viewed, modified = _when(f.accessed_at), _when(f.modified_at)
        used = max((d for d in (viewed, modified) if d), default=None)   # an edit counts as use too
        basis["unknown" if used is None else "viewed" if used == viewed else "modified"] += 1
        folder = by_folder[_top(f.path)]
        folder["files"] += 1
        folder["bytes"] += f.size
        if used is None:
            continue
        age = (now - used).days
        if age < idle_days:
            continue
        tier = next(name for name, floor in reversed(tiers) if age >= floor)
        idle[tier]["files"] += 1
        idle[tier]["bytes"] += f.size
        idle_total["files"] += 1
        idle_total["bytes"] += f.size
        if f.path not in dup_paths:
            idle_unique_bytes += f.size
        folder["idle_bytes"] += f.size
        idle_files.append({"path": f.path, "size": f.size, "last_used": used.date().isoformat(), "age_days": age, "tier": tier})
    idle_files.sort(key=lambda x: -x["size"])

    junk = [f for f in files if f.size == 0 or ("." in f.path.rsplit("/", 1)[-1] and f.path.rsplit(".", 1)[-1].lower() in JUNK_EXT)]
    folders = sorted(({"folder": k, **v} for k, v in by_folder.items()), key=lambda x: -x["idle_bytes"])[:10]
    reclaim_dup = sum(g["reclaimable_bytes"] for g in dup_groups)

    return {
        "scanned": {"files": len(files), "bytes": total_bytes, "skipped_google_native": skipped_native,
                    "no_hash_so_not_compared": no_hash},
        "idle_days_setting": idle_days,
        "duplicates": {"groups": len(dup_groups), "extra_copies": len(dup_paths), "reclaimable_bytes": reclaim_dup,
                       "top": dup_groups[:MAX_GROUPS]},
        "same_name": {"groups": len(name_groups), "top": name_groups[:MAX_GROUPS]},
        "idle": {"total": idle_total, "tiers": idle, "basis_counts": basis, "top": idle_files[:MAX_IDLE_FILES]},
        "by_type": organize.breakdown([(f.path, f.size) for f in files]),
        "junk": {"files": len(junk), "bytes": sum(f.size for f in junk), "top": [f.path for f in junk[:MAX_IDLE_FILES]]},
        "folders": folders,
        "migrate_less": {
            "bytes_if_skip_duplicates": reclaim_dup,
            "bytes_if_skip_duplicates_and_idle": reclaim_dup + idle_unique_bytes,
            "note": "Estimates only. Duplicate copies that are also idle are counted once. Nothing is skipped or deleted "
                    "unless an admin chooses it.",
        },
    }
