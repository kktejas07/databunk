from fastapi import APIRouter, Depends, Query

from .. import audit
from ..db import get_db
from ..security import current_user, require_roles

router = APIRouter(tags=["audit"])
# Admins and auditors read the log; ordinary users do not.
can_read_audit = require_roles("owner", "admin", "auditor")


@router.get("/audit")
async def list_events(
    job_id: str | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(can_read_audit),
):
    db = get_db()
    query = {"org_id": user["org_id"]}
    if job_id:
        query["job_id"] = job_id
    total = await db.audit_events.count_documents(query)
    cursor = db.audit_events.find(query).sort("seq", -1).skip(skip).limit(limit)
    events = [{**{k: v for k, v in e.items() if k != "_id"}, "id": e["_id"]} async for e in cursor]
    return {"total": total, "events": events}


@router.get("/audit/verify")
async def verify_chain(user: dict = Depends(can_read_audit)):
    return await audit.verify(get_db(), user["org_id"])
