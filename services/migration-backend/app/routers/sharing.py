"""Read-only share links for a finished job's audit report.

The report lists file paths and sizes, so a link is limited to one report, expires, can be revoked, and every use is audited.
Only owners and admins can create or revoke links. Tokens are random and stored hashed; the token is shown once, at creation.
"""
import asyncio
import hashlib
import html as htmllib
import secrets
from urllib.parse import parse_qs
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from .. import audit, report
from ..db import get_db
from ..security import can_admin, hash_password, new_id, now, verify_password
from .jobs import _report, get_job

router = APIRouter(tags=["sharing"])

NO_STORE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}


MAX_PIN_FAILURES = 5
PIN_DIGITS = 8


class ShareIn(BaseModel):
    days: int = Field(7, ge=1, le=30)
    require_pin: bool = True


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/jobs/{job_id}/report/share", status_code=201)
async def create_share(job_id: str, body: ShareIn, user: dict = Depends(can_admin)):
    db = get_db()
    await _report(db, user, job_id)  # also checks the job belongs to this organisation
    token = secrets.token_urlsafe(32)
    expires = now() + timedelta(days=body.days)
    share = {"_id": new_id(), "org_id": user["org_id"], "job_id": job_id, "token_hash": _hash(token),
             "created_by": user["_id"], "created_at": now().isoformat(), "expires_at": expires, "revoked": False, "views": 0,
             "pin_hash": None, "pin_failures": 0}
    pin = None
    if body.require_pin:
        pin = "".join(secrets.choice("0123456789") for _ in range(PIN_DIGITS))
        share["pin_hash"] = hash_password(pin)
    await db.report_shares.insert_one(share)
    await audit.record(db, user["org_id"], user["_id"], "report_share_created", job_id,
                       {"share_id": share["_id"], "expires_at": expires.isoformat(), "pin_required": pin is not None})
    return {"share_id": share["_id"], "html_url": f"/api/shared/report/{token}", "pdf_url": f"/api/shared/report/{token}/pdf",
            "expires_at": expires.isoformat(), "pin": pin, "pin_required": pin is not None,
            "note": ("This is the only time the link and PIN are shown. Send them to the reader by two different channels. "
                     "The link locks after 5 wrong PIN attempts." if pin else
                     "This is the only time the link is shown. Anyone who has it can read the report until it expires or is revoked.")}


@router.get("/jobs/{job_id}/report/shares")
async def list_shares(job_id: str, user: dict = Depends(can_admin)):
    db = get_db()
    await get_job(db, user, job_id)
    out = []
    async for s in db.report_shares.find({"job_id": job_id, "org_id": user["org_id"]}).sort("created_at", -1):
        out.append({"share_id": s["_id"], "created_at": s["created_at"], "expires_at": s["expires_at"].isoformat(),
                    "revoked": s["revoked"], "views": s["views"], "pin_required": s.get("pin_hash") is not None,
                    "locked": s.get("pin_failures", 0) >= MAX_PIN_FAILURES})
    return {"shares": out}


@router.delete("/jobs/{job_id}/report/share/{share_id}")
async def revoke_share(job_id: str, share_id: str, user: dict = Depends(can_admin)):
    db = get_db()
    await get_job(db, user, job_id)
    res = await db.report_shares.update_one({"_id": share_id, "job_id": job_id, "org_id": user["org_id"]}, {"$set": {"revoked": True}})
    if res.matched_count == 0:
        raise HTTPException(404, "Share link not found")
    await audit.record(db, user["org_id"], user["_id"], "report_share_revoked", job_id, {"share_id": share_id})
    return {"share_id": share_id, "revoked": True}


async def _find(token: str) -> dict:
    """Finds a usable share. Unknown, expired and revoked links give one identical answer so nobody can probe for old tokens."""
    db = get_db()
    share = await db.report_shares.find_one({"token_hash": _hash(token)})
    expires = share["expires_at"] if share else None
    if expires is not None and expires.tzinfo is None:  # some drivers return naive UTC datetimes
        expires = expires.replace(tzinfo=now().tzinfo)
    if not share or share["revoked"] or expires < now():
        raise HTTPException(404, "This link is not valid")
    return share


async def _form_pin(request: Request) -> str:
    raw = (await request.body())[:2000].decode("utf-8", "ignore")
    return (parse_qs(raw).get("pin", [""])[0]).strip()


async def _open(share: dict, pin: str, kind: str) -> dict:
    """Checks the PIN (when the link has one), counts failures, then returns the report."""
    db = get_db()
    if share.get("pin_hash"):
        # Counted before it is checked; the right PIN sets the count back.
        updated = await db.report_shares.find_one_and_update({"_id": share["_id"], "pin_failures": {"$not": {"$gte": MAX_PIN_FAILURES}}},
                                                             {"$inc": {"pin_failures": 1}}, return_document=True)
        if not updated:
            raise HTTPException(423, "This link is locked after too many wrong PINs. Ask the sender for a new link.")
        if not pin or not verify_password(pin, share["pin_hash"]):
            failures = updated["pin_failures"]
            await audit.record(db, share["org_id"], f"link:{share['_id']}", "report_share_pin_failed", share["job_id"], {"failures": failures})
            if failures >= MAX_PIN_FAILURES:
                raise HTTPException(423, "This link is locked after too many wrong PINs. Ask the sender for a new link.")
            raise HTTPException(403, f"Incorrect PIN. {MAX_PIN_FAILURES - failures} attempts left.")
        await db.report_shares.update_one({"_id": share["_id"]}, {"$set": {"pin_failures": 0}})
    data = await db.reports.find_one({"_id": share["job_id"]})
    if not data:
        raise HTTPException(404, "This link is not valid")
    await db.report_shares.update_one({"_id": share["_id"]}, {"$inc": {"views": 1}})
    await audit.record(db, share["org_id"], f"link:{share['_id']}", "report_share_viewed", share["job_id"], {"format": kind})
    return data


def _pin_page(token: str, message: str = "") -> str:
    note = f'<p style="color:#b00020">{htmllib.escape(message)}</p>' if message else ""
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Protected report</title><body style="font-family:system-ui;max-width:360px;margin:15vh auto;padding:0 16px">'
            f'<h2>Protected report</h2><p>Enter the PIN you were given.</p>{note}'
            f'<form method="post" action="/api/shared/report/{token}"><input name="pin" inputmode="numeric" autocomplete="off" autofocus '
            f'style="font-size:20px;width:100%;padding:8px"><button style="margin-top:12px;padding:8px 16px;font-size:16px">Open report</button></form></body>')


def _with_download_bar(html: str, token: str, pin: str) -> str:
    # The reader already knows the PIN, so it can be placed in the page for the PDF button. Digits only, so nothing can be injected.
    safe = "".join(c for c in pin if c.isdigit())
    bar = (f'<form method="post" action="/api/shared/report/{token}/pdf" style="margin:8px 0"><input type="hidden" name="pin" value="{safe}">'
           f'<button>Download PDF</button></form>') if safe else (f'<p><a href="/api/shared/report/{token}/pdf">Download PDF</a></p>')
    return html.replace("<body>", "<body>" + bar, 1) if "<body>" in html else bar + html


@router.get("/shared/report/{token}", response_class=HTMLResponse)
async def shared_html(token: str):
    share = await _find(token)
    if share.get("pin_hash"):
        return HTMLResponse(_pin_page(token), headers=NO_STORE)
    return HTMLResponse(report.render_html(await _open(share, "", "html")), headers=NO_STORE)


@router.post("/shared/report/{token}", response_class=HTMLResponse)
async def shared_html_with_pin(token: str, request: Request):
    share = await _find(token)
    pin = await _form_pin(request)
    try:
        data = await _open(share, pin, "html")
    except HTTPException as e:
        if e.status_code in (403, 423):
            return HTMLResponse(_pin_page(token, e.detail), status_code=e.status_code, headers=NO_STORE)
        raise
    return HTMLResponse(_with_download_bar(report.render_html(data), token, pin), headers=NO_STORE)


async def _pdf_response(data: dict) -> Response:
    try:
        pdf = await asyncio.to_thread(report.render_pdf, report.render_html(data))
    except report.PdfUnavailable as e:
        raise HTTPException(503, str(e))
    return Response(pdf, media_type="application/pdf", headers={**NO_STORE, "Content-Disposition": 'attachment; filename="migration-report.pdf"'})


@router.get("/shared/report/{token}/pdf")
async def shared_pdf(token: str):
    share = await _find(token)
    if share.get("pin_hash"):
        raise HTTPException(403, "This link needs a PIN. Open the report page and enter it first.")
    return await _pdf_response(await _open(share, "", "pdf"))


@router.post("/shared/report/{token}/pdf")
async def shared_pdf_with_pin(token: str, request: Request):
    share = await _find(token)
    return await _pdf_response(await _open(share, await _form_pin(request), "pdf"))
