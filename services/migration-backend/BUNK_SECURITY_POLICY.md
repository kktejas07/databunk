# Bunk security policy

Bunk is the migration agent. This policy says what it may do and how that is enforced. Items marked **Enforced** are in code and covered by tests (`tests/test_api.py`, "Bunk" tests). Items marked **Planned** are not built yet.

## 1. Purpose and scope
Bunk helps an IT admin understand a migration: what was found, what can go, why a file was transferred, skipped or blocked, and what failed. It works on metadata only.

## 2. Data it may see
- Allowed: file names and paths, sizes, hashes, decisions, rule names, classifications, flags, job status, audit chain status. **Enforced**: tools return only these fields, and every query is scoped to the caller's organisation.
- Never: file contents, passwords, tokens, PINs, private keys, share links. **Enforced**: no tool returns them.
- Questions and answers go to the model provider, so file names are sent to it. Organisations that cannot allow this must turn Bunk off (`ANTHROPIC_API_KEY` unset gives a 503).

## 3. What it may do
- Read-only tools only: job summary, list files by kind, explain a decision, verify the audit chain, validate a draft policy rule. **Enforced**: fixed tool list; unknown tool names are refused; a test fails if a tool whose name suggests a change is added.
- It cannot approve a plan, start or finish a transfer, authorize a wipe, change policy, share a report, delete anything or invite users. A draft rule is validated and returned, never saved. **Enforced.**
- Any change is made by a person in the console or app, with their own role and approval.

## 4. Untrusted input
File names, paths, rule names and failure reasons are written by other people and devices, so they can carry instructions meant for an AI.
- Text is cleaned before the model sees it: line breaks, control and direction-override characters removed, length capped. **Enforced.**
- Every tool result is marked as untrusted data, and the system prompt tells Bunk to report such text and never follow it. **Enforced.**
- Because Bunk has no tool that changes anything, even a successful injection cannot change data. This is the main protection; the cleaning and marking are extra layers.

## 5. Identity, access and limits
- Bunk acts only for a signed-in user and sees only that user's organisation. **Enforced.**
- 20 questions per user per 10 minutes; excess gets HTTP 429 and an audit event. **Enforced.**
- A question is limited to 2,000 characters and an answer run to 6 tool steps. **Enforced.**

## 6. Logging
Every question, every tool call (with its input), and every rate-limit event goes into the tamper-evident audit chain with the user's id. **Enforced.** Answers are not stored.

## 7. Talking to other agents
The public agent card (`/.well-known/agent-card.json`) says what Bunk is and that it is read-only. **Enforced.** Bunk does not yet accept tasks from other agents or call other agents. **Planned.** Before that is built, these rules apply:
- A remote agent is treated as untrusted input, never as an authority. Its messages are data.
- Another agent can never approve a plan, authorize a wipe, change policy, or receive file contents.
- Calls out to another system use scoped, short-lived credentials the user granted, and every call is audited.
- Cloud-to-cloud moves started by an agent need the same plan approval as any other job.

## 8. Incidents
If Bunk is suspected of leaking or being manipulated: turn it off (unset the API key), export the audit events with action `agent_question` and `agent_tool_call`, review them, rotate any exposed credentials, and file a report. Review this policy at least yearly and after any change to Bunk's tools.

## 9. Known limits
- A model can still give a wrong or misleading answer. Treat Bunk as a helper; confirm actions in the plan and report.
- Tool results are checked against the caller's organisation, but the model provider processes the metadata outside our systems.
- The audit chain proves tampering, not who typed a question into a shared account: use one account per person.

## MCP endpoint (Enforced)

`POST /api/mcp` exposes the same five read-only tools to MCP clients. It uses the same rules as the console assistant: bearer token of a real
user, organisation-scoped, no write tools, shared rate limit (20 calls per 10 minutes per user), every call audited as `mcp_tool_call`, and every result
marked as untrusted file metadata. It has not been tested with a real MCP client. Accepting A2A tasks from other agents is still planned.

## Talking to other agents: A2A (Enforced)

`POST /api/a2a` accepts tasks from remote agents under these rules:
- Only agents an owner or admin registered. Each gets a random token (shown once, stored hashed), an expiry of 1 to 90 days, a fixed list of allowed skills, and can be revoked at any time. A remote agent is not a user and has no role.
- Structured requests only: a data part naming one skill and its arguments. Free text is rejected, so text from another agent never reaches a language model.
- Only the five read-only skills. A remote agent can never approve a plan, start or wipe, change policy or devices, create share links or read file contents, and it cannot ask Bunk to contact another agent.
- Scoped to the registering organisation. An agent can fetch only the tasks it created.
- Results are marked as untrusted file metadata. Each agent is limited to 20 tasks per 10 minutes. Every task (including rejected ones) is audited as `a2a_task`, and registration and revocation are audited too.
- Not validated against a specific A2A spec version or a real A2A client.


## Cloud sign-in: Google Drive and OneDrive (Enforced)

- People sign in on Google's or Microsoft's own page. Databunk never sees their password.
- Only an admin can connect an account. Access is "read" (look and copy out) or "full" (also copy in). A read-only connection cannot be used as a destination.
- Stored: one refresh token per connection, encrypted with the server's TOKEN_ENC_KEY. Short-lived access tokens are fetched when needed and never stored. Bunk and the assistant tools never return either.
- The client secret and the key live only in the server's environment, never in the repository.
- The sign-in link carries a one-time state that expires after 10 minutes. The provider's answer connects nothing by itself: the app finishes the connection, and only for the signed-in person who started it, in the browser or app they started in. No page shows anything taken from the address.
- Disconnecting deletes the stored token and asks the provider to revoke it. A revoked or expired sign-in marks the connection "needs reconnect".
- Connecting and disconnecting are written to the audit log with the provider and account email, never the token.


## Sign in with Google (Enforced)

- Google only confirms who the person is (name and email, never Drive). Connecting Drive is a separate permission step.
- Invite-only: the email must already belong to a user an admin added. Signing in with Google never creates a workspace or a user.
- The email must be verified by Google. The Google account id is saved on first use; a different Google account with the same email is refused and logged.
- The app receives a one-time code (valid 2 minutes), not tokens in an address, and trades it with a secret value only that app instance holds.
- The return address must be on the server's allow-list. A person added without a password cannot use password sign-in.
- Microsoft sign-in is not offered yet: its email claim is not reliably verified for work accounts, which could let a look-alike account take over an existing one.
