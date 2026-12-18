"""Policy engine: ordered rules, first match wins, default allow."""
from typing import Literal

from pydantic import BaseModel, Field

Action = Literal["allow", "block", "skip", "require_encryption", "require_approval"]
Classification = Literal["public", "internal", "confidential", "restricted"]


class Conditions(BaseModel):
    extensions: list[str] | None = None
    min_size: int | None = Field(None, ge=0)
    max_size: int | None = Field(None, ge=0)
    path_contains: list[str] | None = None
    classification: list[Classification] | None = None
    is_duplicate: bool | None = None
    is_junk: bool | None = None
    transport: list[str] | None = None
    target_type: list[Literal["device", "cloud"]] | None = None


class Rule(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    priority: int = Field(ge=0, le=10000)
    conditions: Conditions = Conditions()
    action: Action


def _rule(name, priority, action, **conditions):
    return {"name": name, "priority": priority, "action": action, "conditions": conditions}


_COMMON = [
    _rule("Skip junk files", 10, "skip", is_junk=True),
    _rule("Skip exact duplicates", 20, "skip", is_duplicate=True),
]

TEMPLATES: dict[str, list[dict]] = {
    "baseline": list(_COMMON),
    "corporate_offboarding": _COMMON
    + [
        _rule("Block personal folders", 30, "block", path_contains=["/personal/", "/private/", "whatsapp"]),
        _rule("Approval for sensitive files", 40, "require_approval", classification=["confidential", "restricted"]),
    ],
    "regulated_data": _COMMON
    + [
        _rule("Block restricted files to cloud", 30, "block", classification=["restricted"], target_type=["cloud"]),
        _rule("Approval for restricted files", 40, "require_approval", classification=["restricted"]),
        _rule("Encrypt confidential files", 50, "require_encryption", classification=["confidential"]),
    ],
}


def matches(cond: dict, facts: dict) -> bool:
    """Every condition that is set must hold; an empty condition set matches all files."""
    c = {k: v for k, v in cond.items() if v is not None}
    if "extensions" in c and facts["ext"] not in [e.lower().lstrip(".") for e in c["extensions"]]:
        return False
    if "min_size" in c and facts["size"] < c["min_size"]:
        return False
    if "max_size" in c and facts["size"] > c["max_size"]:
        return False
    if "path_contains" in c and not any(p.lower() in facts["path"].lower() for p in c["path_contains"]):
        return False
    if "classification" in c and facts["classification"] not in c["classification"]:
        return False
    if "is_duplicate" in c and facts["is_duplicate"] != c["is_duplicate"]:
        return False
    if "is_junk" in c and facts["is_junk"] != c["is_junk"]:
        return False
    if "transport" in c and facts["transport"] not in c["transport"]:
        return False
    if "target_type" in c and facts["target_type"] not in c["target_type"]:
        return False
    return True


def evaluate(rules: list[dict], facts: dict) -> tuple[str, str]:
    for rule in sorted(rules, key=lambda r: r["priority"]):
        if matches(rule.get("conditions", {}), facts):
            return rule["action"], rule["name"]
    return "allow", "Default: allow"


DECISION = {
    "allow": "transfer",
    "require_encryption": "transfer",
    "skip": "skip",
    "block": "block",
    "require_approval": "pending_approval",
}


async def load_rules(db, org_id: str) -> list[dict]:
    doc = await db.policies.find_one({"_id": org_id})
    return doc["rules"] if doc else TEMPLATES["baseline"]
