"""Audit report for a finished migration: JSON data plus an HTML rendering."""
import html
from collections import defaultdict

from . import audit
from .security import now

SAMPLE = 50
LISTED = 500                                   # longest list of names in a report; GET /jobs/{id}/left-behind pages through all of them
IDLE_RULE = "Skipped as unused (your choice)"
IDLE_RULES = (IDLE_RULE, "Skipped as idle")     # the second is how plans made before January 2027 were saved


def human(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def why_left(f: dict) -> str:
    """Why a file of the plan stays behind, in plain words."""
    flags = f.get("flags") or {}
    rule = f.get("rule") or ""
    if rule.startswith(IDLE_RULES):
        return "Not used for a long time. Not copied: it exists only in the source"
    why = [f"Blocked by policy: {rule}" if f.get("decision") == "block" else rule]
    if flags.get("duplicate_of"):
        why.append(f"same content as {flags['duplicate_of']}")
    if flags.get("junk"):
        why.append("empty, temporary or system file")
    return ", ".join(why)


def _bucket():
    return {"files": 0, "bytes": 0}


def _add(bucket: dict, f: dict):
    bucket["files"] += 1
    bucket["bytes"] += f["size"]


async def build(db, job: dict) -> dict:
    totals = defaultdict(_bucket)
    by_class = defaultdict(_bucket)
    by_rule: dict[str, dict] = {}
    dup_groups: dict[str, list[str]] = defaultdict(list)
    dup_bytes = 0
    stale, large, near, failed, left, unused = [], [], [], [], [], _bucket()
    mismatches = 0

    async for f in db.files.find({"job_id": job["_id"]}):
        flags = f.get("flags") or {}
        _add(totals["scanned"], f)
        _add(totals[f.get("decision") or "undecided"], f)
        _add(by_class[f.get("classification") or "internal"], f)
        rule = by_rule.setdefault(f.get("rule") or "Default: allow",
                                  {"rule": f.get("rule") or "Default: allow", "decision": f.get("decision"), **_bucket()})
        _add(rule, f)
        if flags.get("duplicate_of"):
            dup_groups[flags["duplicate_of"]].append(f["path"])
            dup_bytes += f["size"]
        if flags.get("stale"):
            stale.append(f)
        if flags.get("large"):
            large.append(f)
        if flags.get("near_duplicate"):
            near.append(f["path"])
        if f.get("decision") in ("skip", "block"):
            left.append({"path": f["path"], "size": f["size"], "reason": why_left(f)})
            if (f.get("rule") or "").startswith(IDLE_RULES):
                _add(unused, f)
        if f.get("state") == "verified":
            _add(totals["verified"], f)
            if f.get("target_sha256") != f["sha256"]:
                mismatches += 1
        elif f.get("state") == "failed":
            _add(totals["failed"], f)
            failed.append({"path": f["path"], "size": f["size"], "reason": f.get("fail_reason", "unknown")})

    def top(items):
        items = sorted(items, key=lambda f: -f["size"])[:SAMPLE]
        return [{"path": f["path"], "size": f["size"], "modified_at": f.get("modified_at")} for f in items]

    chain = await audit.verify(db, job["org_id"])
    dup_files = sum(len(v) for v in dup_groups.values())
    report = {
        "job": {k: job.get(k) for k in ("_id", "status", "transport", "target_type", "cloud_provider",
                                        "source_device_id", "target_device_id", "chunk_size",
                                        "created_by", "created_at", "started_at", "finished_at")},
        "generated_at": now().isoformat(),
        "totals": {k: dict(v) for k, v in totals.items()},
        "classification": {k: dict(v) for k, v in by_class.items()},
        "duplicates": {
            "files": dup_files, "bytes_saved": dup_bytes,
            "groups": [{"kept": k, "copies": v} for k, v in list(dup_groups.items())[:SAMPLE]],
        },
        "near_duplicates": {"files": len(near), "sample": near[:SAMPLE]},
        "stale": {"files": len(stale), "bytes": sum(f["size"] for f in stale), "sample": top(stale)},
        "large": {"files": len(large), "bytes": sum(f["size"] for f in large), "sample": top(large)},
        "policy": sorted(by_rule.values(), key=lambda r: -r["files"]),
        "failed_files": failed[:500],
        "left_behind": sorted(left, key=lambda x: x["path"])[:LISTED],
        "unused_not_copied": unused,
        "left_out": job.get("left_out") or [],
        "verification": {"verified_files": totals["verified"]["files"], "hash_mismatches": mismatches},
        "audit": chain,
    }
    report["recommendations"] = recommend(report)
    return report


def recommend(r: dict) -> list[str]:
    t, out = r["totals"], []
    if r["duplicates"]["files"]:
        out.append(f"Delete {r['duplicates']['files']} duplicate copies on the source to free "
                   f"{human(r['duplicates']['bytes_saved'])}; one copy of each was kept.")
    if r["near_duplicates"]["files"]:
        out.append(f"Review {r['near_duplicates']['files']} near-duplicate photos by eye before deleting any.")
    if r["unused_not_copied"]["files"]:
        out.append(f"{r['unused_not_copied']['files']} files ({human(r['unused_not_copied']['bytes'])}) were skipped as unused and exist only "
                   "in the source. Copy the ones you want to keep before you remove anything there.")
    if r["stale"]["files"]:
        out.append(f"Look through {r['stale']['files']} files not modified for a long time ({human(r['stale']['bytes'])}) and decide "
                   "whether you still need them.")
    if r["large"]["files"]:
        out.append(f"Check {r['large']['files']} large files ({human(r['large']['bytes'])}); "
                   "they take most of the transfer time.")
    if t.get("block", {}).get("files"):
        out.append(f"{t['block']['files']} files were blocked by policy and remain only on the source.")
    if t.get("failed", {}).get("files"):
        out.append(f"Re-run the transfer for {t['failed']['files']} failed files before wiping the source.")
    left = sum(x["files"] for x in r["left_out"])
    if left:
        out.append(f"{left} items could not be moved and exist only in the source. See the list before you remove anything there.")
    if not r["audit"]["ok"]:
        out.append("The audit chain failed verification. Treat this report as unreliable and investigate.")
    if not out:
        out.append("No action needed: every approved file was transferred and verified.")
    return out


def render_html(r: dict) -> str:
    e = html.escape
    t = r["totals"]

    def row(label, key):
        b = t.get(key, {"files": 0, "bytes": 0})
        return f"<tr><td>{label}</td><td>{b['files']}</td><td>{human(b['bytes'])}</td></tr>"

    def listing(items):
        if not items:
            return "<p>None.</p>"
        return "<ul>" + "".join(f"<li>{e(i['path'])} ({human(i['size'])})</li>" for i in items) + "</ul>"

    left_rows = "".join(
        f"<li>{e(x['reason'])}: {x['files']}. For example {e(', '.join(x['examples'][:5]))}</li>" for x in r.get("left_out", []))
    n_left = sum(t.get(k, {}).get("files", 0) for k in ("skip", "block"))
    left_list = "<ul>" + "".join(f"<li>{e(x['path'])} ({human(x['size'])}): {e(x['reason'])}</li>" for x in r["left_behind"]) + "</ul>" if n_left else "<p>None.</p>"
    if n_left > len(r["left_behind"]):
        left_list += f"<p>And {n_left - len(r['left_behind'])} more.</p>"
    policy_rows = "".join(
        f"<tr><td>{e(p['rule'])}</td><td>{e(str(p['decision']))}</td><td>{p['files']}</td><td>{human(p['bytes'])}</td></tr>"
        for p in r["policy"])
    class_rows = "".join(
        f"<tr><td>{e(k)}</td><td>{v['files']}</td><td>{human(v['bytes'])}</td></tr>"
        for k, v in r["classification"].items())
    dup_rows = "".join(
        f"<li>Kept {e(g['kept'])}; skipped {len(g['copies'])}: {e(', '.join(g['copies'][:5]))}</li>"
        for g in r["duplicates"]["groups"])
    recs = "".join(f"<li>{e(x)}</li>" for x in r["recommendations"])
    chain = r["audit"]
    job = r["job"]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Migration audit report {e(job['_id'])}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}}
table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}}td,th{{border:1px solid #ccc;padding:.4rem .6rem;text-align:left}}
th{{background:#f2f2f2}}h2{{margin-top:2rem}}code{{word-break:break-all}}</style></head><body>
<h1>Migration audit report</h1>
<p>Job <code>{e(job['_id'])}</code>, status <strong>{e(str(job['status']))}</strong>, transport {e(str(job['transport']))},
target {e(str(job['target_type']))}. Generated {e(r['generated_at'])} (UTC).</p>
<h2>Totals</h2><table><tr><th></th><th>Files</th><th>Size</th></tr>
{row('Scanned', 'scanned')}{row('Approved for transfer', 'transfer')}{row('Verified on target', 'verified')}
{row('Skipped', 'skip')}{row('Blocked', 'block')}{row('Failed', 'failed')}</table>
<h2>Recommendations</h2><ul>{recs}</ul>
<h2>Verification</h2><p>{r['verification']['verified_files']} files verified by SHA-256 on source and target;
{r['verification']['hash_mismatches']} mismatches.</p>
<p>Audit chain: <strong>{'intact' if chain['ok'] else 'BROKEN'}</strong>, {chain['events']} events, head <code>{e(chain['head'])}</code>.</p>
<h2>Policy decisions</h2><table><tr><th>Rule</th><th>Decision</th><th>Files</th><th>Size</th></tr>{policy_rows}</table>
<h2>Classification</h2><table><tr><th>Level</th><th>Files</th><th>Size</th></tr>{class_rows}</table>
<h2>Duplicates</h2><p>{r['duplicates']['files']} duplicate copies, {human(r['duplicates']['bytes_saved'])} saved.</p><ul>{dup_rows}</ul>
<h2>Stale files</h2>{listing(r['stale']['sample'])}
<h2>Large files</h2>{listing(r['large']['sample'])}
<h2>Failed files</h2>{listing(r['failed_files'])}
<h2>Left behind by the plan</h2>{left_list}
<h2>Not moved</h2>{f'<ul>{left_rows}</ul>' if left_rows else '<p>None.</p>'}
</body></html>"""


class PdfUnavailable(Exception):
    pass


def render_pdf(html: str) -> bytes:
    """Turns the HTML report into a PDF with wkhtmltopdf. The tool must be installed on the server (apt install wkhtmltopdf)."""
    import shutil
    import subprocess
    exe = shutil.which("wkhtmltopdf")
    if not exe:
        raise PdfUnavailable("wkhtmltopdf is not installed on the server")
    # Page content comes from our own report; local file access and JavaScript are off so nothing in a file name can run or read files.
    proc = subprocess.run([exe, "--quiet", "--disable-local-file-access", "--disable-javascript", "--page-size", "A4",
                           "--margin-top", "15mm", "--margin-bottom", "15mm", "-", "-"],
                          input=html.encode("utf-8"), capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout.startswith(b"%PDF"):
        raise PdfUnavailable("PDF rendering failed")
    return proc.stdout
