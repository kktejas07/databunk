from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import audit, policy
from ..db import get_db
from ..security import can_admin, current_user, now

router = APIRouter(tags=["policy"])


class PolicyIn(BaseModel):
    rules: list[policy.Rule] = Field(max_length=200)


async def _save(db, admin: dict, rules: list[dict], source: str) -> dict:
    rules = sorted(rules, key=lambda r: r["priority"])
    await db.policies.replace_one(
        {"_id": admin["org_id"]},
        {"_id": admin["org_id"], "rules": rules, "updated_by": admin["_id"], "updated_at": now().isoformat()},
        upsert=True)
    await audit.record(get_db(), admin["org_id"], admin["_id"], "policy_changed",
                       detail={"source": source, "rules": [r["name"] for r in rules]})
    return {"rules": rules}


@router.get("/policy")
async def read_policy(user: dict = Depends(current_user)):
    db = get_db()
    doc = await db.policies.find_one({"_id": user["org_id"]})
    return {"rules": doc["rules"] if doc else policy.TEMPLATES["baseline"], "custom": bool(doc)}


@router.get("/policy/templates")
async def templates(user: dict = Depends(current_user)):
    return policy.TEMPLATES


@router.put("/policy")
async def replace_policy(body: PolicyIn, admin: dict = Depends(can_admin)):
    return await _save(get_db(), admin, [r.model_dump() for r in body.rules], "custom")


@router.post("/policy/templates/{name}")
async def apply_template(name: str, admin: dict = Depends(can_admin)):
    if name not in policy.TEMPLATES:
        raise HTTPException(404, f"No template '{name}'. Available: {', '.join(policy.TEMPLATES)}")
    return await _save(get_db(), admin, policy.TEMPLATES[name], f"template:{name}")
