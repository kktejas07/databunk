"""Public description of Bunk so other agents and tools can discover what it does and how to authenticate.
Modelled on the A2A "agent card" idea; it is not validated against a specific A2A spec version and Bunk accepts structured, read-only A2A tasks from agents an admin has registered.
It exposes nothing about any customer: only what Bunk is, what it can do, and that it is read-only."""
from fastapi import APIRouter

router = APIRouter(tags=["agent"])

CARD = {
    "name": "Bunk",
    "description": "Migration agent for the data migration platform. Explains what a migration found and why files were transferred, "
                   "skipped or blocked, and drafts policy rules for a human to review. Read-only; never sees file contents.",
    "version": "0.1",
    "skills": [
        {"id": "summarise_job", "name": "Summarise a migration", "description": "Status, totals, preflight issues and recommendations."},
        {"id": "list_files", "name": "List files by kind", "description": "Duplicates, stale, large, junk, blocked, skipped or failed files."},
        {"id": "explain_decision", "name": "Explain a decision", "description": "Why one file was transferred, skipped or blocked."},
        {"id": "verify_audit", "name": "Verify the audit log", "description": "Check the tamper-evident chain."},
        {"id": "draft_policy_rule", "name": "Draft a policy rule", "description": "Validates a rule; never saves it."},
    ],
    "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
    "security": [{"bearer": []}],
    "capabilities": {"readOnly": True, "canChangeData": False, "seesFileContent": False, "acceptsA2ATasks": True, "a2aInput": "structured skill requests only; free text is rejected"},
    "endpoint": "/api/assistant/ask",
    "a2a": {"endpoint": "/api/a2a", "methods": ["message/send", "tasks/get"], "auth": "registered agent token"},
    "mcp": {"endpoint": "/api/mcp", "protocolVersion": "2025-06-18", "tools": "read-only"},
    "policy": "Every question and tool call is written to the tamper-evident audit log. Changes always need a human approval.",
}


@router.get("/.well-known/agent-card.json")
async def agent_card():
    return CARD
